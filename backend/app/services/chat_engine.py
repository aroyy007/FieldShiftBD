from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any
from typing import cast
from uuid import UUID

import httpx
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.chat import ChatMessage, Conversation
from app.models.core import AgriculturalKnowledge, Crop, Farmer, Farmland
from app.models.profile import FarmerProfile
from app.models.season import GrowthStage, Season, SeasonPlan
from app.models.state import Problem, Task
from app.models.weather import WeatherAlert
from app.services.m1_reference import (
    ReferenceDataError,
    land_type as resolve_land_type,
    resolve_location,
)
from app.services.m2_source_policy import is_valid_automated_acceptance
from app.services.m5_language import (
    detect_bangla_intent,
    extract_measurements,
    normalize_bengali_digits,
    parse_bangla_date,
)
from app.schemas.chat import (
    ChatIntent,
    ChatMessageRead,
    ChatResponse,
    FarmContextSummary,
)

logger = logging.getLogger(__name__)


@dataclass
class AggregatedFarmContext:
    farmland: Farmland
    farmer: Farmer
    profile: FarmerProfile | None
    active_season: Season | None
    active_crop: Crop | None
    growth_stage: GrowthStage | None
    pending_tasks: list[Task]
    open_problems: list[Problem]
    recent_weather_alerts: list[WeatherAlert]
    knowledge_snippets: list[str]
    missing_onboarding_fields: list[str]


def aggregate_farmland_context(
    db: Session, farmland_id: UUID, farmer_id: UUID
) -> AggregatedFarmContext:
    farmland = db.scalar(
        select(Farmland).where(
            Farmland.id == farmland_id, Farmland.farmer_id == farmer_id
        )
    )
    if farmland is None:
        raise ValueError("Farmland not found or access denied")

    farmer = db.scalar(select(Farmer).where(Farmer.id == farmer_id))
    profile = db.scalar(
        select(FarmerProfile).where(FarmerProfile.farmer_id == farmer_id)
    )

    # Active Season & Crop & Stage
    active_season = db.scalar(
        select(Season)
        .where(Season.farmland_id == farmland_id, Season.status == "active")
        .order_by(Season.updated_at.desc())
        .limit(1)
    )

    active_crop = None
    growth_stage = None
    if active_season:
        active_crop = db.scalar(
            select(Crop).where(Crop.id == active_season.crop_id)
        )
        if active_season.current_growth_stage_id:
            growth_stage = db.scalar(
                select(GrowthStage).where(
                    GrowthStage.id == active_season.current_growth_stage_id
                )
            )

    # Tasks
    tasks = []
    if active_season:
        tasks = list(
            db.scalars(
                select(Task)
                .where(
                    Task.season_id == active_season.id,
                    Task.status.in_(["pending", "in_progress"]),
                )
                .order_by(Task.due_at.asc().nulls_last())
                .limit(5)
            ).all()
        )

    # Open Problems
    open_problems = list(
        db.scalars(
            select(Problem)
            .where(
                Problem.farmland_id == farmland_id,
                Problem.status.in_(["open", "investigating"]),
            )
            .order_by(Problem.created_at.desc())
            .limit(5)
        ).all()
    )

    # Recent Weather Alerts
    weather_alerts = list(
        db.scalars(
            select(WeatherAlert)
            .where(
                WeatherAlert.farmland_id == farmland_id,
                WeatherAlert.status.in_(["new", "read"]),
            )
            .order_by(WeatherAlert.created_at.desc())
            .limit(3)
        ).all()
    )

    # Agricultural Knowledge
    knowledge_snippets: list[str] = []
    if active_crop:
        # Only currently effective rows, and reviewerless rows only when their
        # automated source policy still validates (same gate M2 applies).
        today = datetime.now(ZoneInfo("Asia/Dhaka")).date()
        candidates = db.scalars(
            select(AgriculturalKnowledge)
            .where(
                AgriculturalKnowledge.crop_id == active_crop.id,
                AgriculturalKnowledge.review_status == "approved",
                or_(AgriculturalKnowledge.effective_from.is_(None), AgriculturalKnowledge.effective_from <= today),
                or_(AgriculturalKnowledge.effective_to.is_(None), AgriculturalKnowledge.effective_to >= today),
                or_(
                    AgriculturalKnowledge.crop_variety_id.is_(None),
                    AgriculturalKnowledge.crop_variety_id == active_season.crop_variety_id,
                ),
            )
            .order_by(AgriculturalKnowledge.crop_variety_id.is_(None), AgriculturalKnowledge.category)
        ).all()
        try:
            farm_regions = resolve_location(
                farmland.division, farmland.district, farmland.upazila, farmland.country_code
            ).region_codes()
        except ReferenceDataError:
            farm_regions = set()
        farm_regions |= {
            value.casefold() for value in (farmland.division, farmland.district, farmland.upazila) if value
        }
        farm_regions = {value.casefold() for value in farm_regions}
        records = [
            r for r in candidates
            if (r.region_code is None or r.region_code.casefold() in farm_regions)
            and (r.reviewed_by is not None or is_valid_automated_acceptance(
                r, r.content if isinstance(r.content, dict) else {}, crop_name=active_crop.name
            ))
        ][:5]
        for r in records:
            content_dict = r.content if isinstance(r.content, dict) else {}
            factor = content_dict.get("factor") or r.category
            knowledge_snippets.append(
                f"[{r.category}/{factor}] {json.dumps(content_dict)}"
            )

    # Missing onboarding fields
    missing_fields = []
    if not farmland.soil_type:
        missing_fields.append("soil_type")
    if farmland.irrigation_available is None:
        missing_fields.append("irrigation_available")
    if not farmland.water_source:
        missing_fields.append("water_source")
    if not farmland.farming_method:
        missing_fields.append("farming_method")

    return AggregatedFarmContext(
        farmland=farmland,
        farmer=farmer,
        profile=profile,
        active_season=active_season,
        active_crop=active_crop,
        growth_stage=growth_stage,
        pending_tasks=tasks,
        open_problems=open_problems,
        recent_weather_alerts=weather_alerts,
        knowledge_snippets=knowledge_snippets,
        missing_onboarding_fields=missing_fields,
    )


def classify_intent(message_text: str) -> ChatIntent:
    bangla_intent = detect_bangla_intent(message_text)
    if bangla_intent is not None:
        return cast(ChatIntent, bangla_intent)

    text = message_text.lower()
    if any(
        w in text
        for w in [
            "disease",
            "leaf",
            "pest",
            "spots",
            "yellow",
            "blight",
            "fungus",
            "sick",
            "damage",
            "পোকা",
            "রোগ",
            "দাগ",
        ]
    ):
        return "disease_inquiry"
    if any(
        w in text
        for w in [
            "weather",
            "rain",
            "temp",
            "storm",
            "cold",
            "frost",
            "forecast",
            "বৃষ্টি",
            "আবহাওয়া",
            "ঝড়",
        ]
    ):
        return "weather_inquiry"
    if any(
        w in text
        for w in [
            "soil",
            "land type",
            "irrigation",
            "water source",
            "equipment",
            "farm budget",
            "budget",
            "farm resource",
            "resources",
            "মাটি",
            "জমির ধরন",
            "সেচ",
            "পানির উৎস",
            "সরঞ্জাম",
            "বাজেট",
        ]
    ):
        return "resource_inquiry"
    if any(
        w in text
        for w in [
            "task",
            "todo",
            "schedule",
            "fertilizer",
            "irrigate",
            "water",
            "harvest",
            "weeding",
            "কাজ",
            "সার",
            "সেচ",
        ]
    ):
        return "task_inquiry"
    if any(
        w in text
        for w in [
            "recommend",
            "which crop",
            "variety",
            "suitable",
            "plant",
            "crop choice",
            "জাত",
            "ফসল",
        ]
    ):
        return "crop_advice"
    if any(
        w in text
        for w in [
            "profile",
            "setup",
            "onboard",
            "location",
            "land area",
            "তথ্য",
            "অনবোর্ডিং",
        ]
    ):
        return "onboarding_help"
    return "general_qa"


def build_system_prompt(ctx: AggregatedFarmContext) -> str:
    crop_name = ctx.active_crop.name if ctx.active_crop else "No active crop"
    stage_name = ctx.growth_stage.name if ctx.growth_stage else "Not established"
    location = (
        f"{ctx.farmland.upazila or ''}, {ctx.farmland.district or ''}, {ctx.farmland.division or 'Bangladesh'}"
    )

    tasks_str = (
        "; ".join(
        f"{t.title} ({t.priority}, due {t.due_at.strftime('%Y-%m-%d') if t.due_at else 'unspecified'})"
            for t in ctx.pending_tasks
        )
        or "None pending"
    )

    problems_str = (
        "; ".join(
            f"{p.category} ({p.severity}, {p.status}): {p.description}"
            for p in ctx.open_problems
        )
        or "None"
    )

    alerts_str = (
        "; ".join(f"{a.severity.upper()}: {a.title} - {a.message}" for a in ctx.recent_weather_alerts)
        or "None"
    )

    knowledge_str = (
        "\n".join(f"- {k}" for k in ctx.knowledge_snippets)
        or "Standard Bangladesh agricultural guidelines apply."
    )

    return f"""You are FieldShift AI, a season-long agricultural assistant and farm manager for Bangladesh farmers.
You speak clearly, respectfully, and practically in the farmer's language (Bengali or English depending on how they address you).

FARM PROFILE & OPERATIONAL CONTEXT:
- Farmer: {ctx.farmer.name if ctx.farmer else 'Farmer'}
- Farming Experience: {ctx.profile.farming_experience_years if ctx.profile and ctx.profile.farming_experience_years is not None else 'Not specified'} years
- Livestock: {', '.join(ctx.profile.livestock or []) if ctx.profile and ctx.profile.livestock else 'Not specified'}
- Farmland: {ctx.farmland.name} ({location})
- Village/locality: {ctx.farmland.village_or_locality or 'Not specified'}
- Land Area: {ctx.farmland.land_area_sqm} sqm ({ctx.farmland.land_area_display_unit})
- Soil Type: {ctx.farmland.soil_type or 'Not specified'}
- Land Type: {ctx.farmland.land_type or 'Not specified'}
- Irrigation: {'Available' if ctx.farmland.irrigation_available is True else 'Not available' if ctx.farmland.irrigation_available is False else 'Not specified'} (Source: {ctx.farmland.water_source or 'Unspecified'})
- Available Equipment: {', '.join(ctx.farmland.equipment or []) or 'Not specified'}
- Farm Budget: {ctx.farmland.budget_amount} {ctx.farmland.budget_currency if ctx.farmland.budget_amount is not None else ''}
- Previous Crop: {ctx.farmland.previous_crop or 'Not specified'}
- Previous Yield: {ctx.farmland.previous_yield_amount if ctx.farmland.previous_yield_amount is not None else 'Not specified'} {ctx.farmland.previous_yield_unit or ''}
- Farming Method: {ctx.farmland.farming_method or 'Conventional/Mixed'}
- Active Crop: {crop_name} (Variety: {ctx.active_season.variety_name if ctx.active_season else 'N/A'})
- Season Status: {ctx.active_season.status if ctx.active_season else 'No active season'}
- Season Dates: {ctx.active_season.planting_date if ctx.active_season else 'No active season'} to {ctx.active_season.expected_harvest_date if ctx.active_season else 'N/A'}
- Current Growth Stage: {stage_name}
- Pending Tasks (with due dates): {tasks_str}
- Open Farm Problems: {problems_str}
- Active Weather Alerts: {alerts_str}

APPROVED AGRONOMIC EVIDENCE:
{knowledge_str}

RULES:
1. Always ground your advice in this specific farmland's crop, soil, stage, tasks, and weather.
2. If the farmer asks about disease or plant health, encourage them to upload a photo for visual disease diagnosis in the Crop Health tab.
3. If weather alerts are present, factor them into any irrigation or spraying advice.
4. Keep advice practical, actionable, and safe. Do not invent ungrounded chemical recipes.
"""


def generate_gemini_reply(
    prompt_system: str,
    history_messages: list[ChatMessage],
    new_message: str,
) -> str | None:
    if settings.OFFLINE_MODE:
        return None
    secret = settings.GEMINI_API_KEY
    api_key = secret.get_secret_value().strip() if secret is not None else ""
    if not api_key:
        return None

    # Construct conversation turns
    turns = [{"role": "system", "parts": [{"text": prompt_system}]}]
    for msg in history_messages[-6:]:
        role = "user" if msg.sender_type == "farmer" else "model"
        turns.append({"role": role, "parts": [{"text": msg.message or ""}]})
    turns.append({"role": "user", "parts": [{"text": new_message}]})

    payload = {
        "model": settings.GEMINI_MODEL,
        "contents": turns[1:],
        "systemInstruction": {"parts": [{"text": prompt_system}]},
        "generationConfig": {
            "temperature": 0.3,
            # Thinking tokens count against maxOutputTokens; without a minimal
            # thinking level a Gemini 3.x model spends the whole budget thinking
            # and returns a cut-off answer.
            "maxOutputTokens": 1024,
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }

    try:
        with httpx.Client(
            base_url="https://generativelanguage.googleapis.com",
            headers={"x-goog-api-key": api_key},
            timeout=settings.GEMINI_TIMEOUT_SECONDS,
        ) as client:
            resp = client.post(
                f"/v1beta/models/{settings.GEMINI_MODEL}:generateContent",
                json=payload,
            )
            if resp.status_code == 200:
                data = resp.json()
                candidates = data.get("candidates", [])
                if candidates:
                    return _gemini_reply_text(candidates[0])
            else:
                logger.warning(
                    "Gemini API returned status %s for model %s",
                    resp.status_code,
                    settings.GEMINI_MODEL,
                )
    except httpx.HTTPError as exc:
        logger.warning("Gemini HTTP call failed: %s", exc)
    except Exception:
        logger.exception("Unexpected error calling Gemini API")
    return None


def _gemini_reply_text(candidate: dict[str, Any]) -> str | None:
    """Join the answer parts (never thought summaries); None when it was cut off."""
    if candidate.get("finishReason") not in (None, "STOP"):
        logger.warning("Gemini reply discarded: finishReason=%s", candidate.get("finishReason"))
        return None
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(
        part["text"] for part in parts if isinstance(part.get("text"), str) and not part.get("thought")
    ).strip()
    return text or None


def generate_fallback_reply(intent: ChatIntent, ctx: AggregatedFarmContext, message_text: str) -> str:
    crop_name = ctx.active_crop.name if ctx.active_crop else "your crop"
    stage_name = ctx.growth_stage.name if ctx.growth_stage else "current growth phase"
    uses_bangla = any("\u0980" <= character <= "\u09ff" for character in message_text)

    if intent == "disease_inquiry":
        crop_context = ctx.active_crop.name if ctx.active_crop else "your field"
        if uses_bangla:
            return (
                f"{crop_context} ফসলে সমস্যা দেখলে Crop Health & Disease ট্যাবে পাতার পরিষ্কার ছবি দিন। "
                "এটি প্রাথমিক স্ক্রিনিং; ফলটি মাঠে মিলিয়ে নিন এবং নিশ্চিত না হয়ে ওষুধ প্রয়োগ করবেন না।"
            )
        return (
            f"For issues with {crop_context}, please upload a photo in the Crop Health & Disease tab. "
            "Our AI will analyze the visible symptoms and record the diagnosis directly in your farm problems list."
        )
    elif intent == "resource_inquiry":
        farmland = ctx.farmland
        irrigation = (
            "Available"
            if farmland.irrigation_available is True
            else "Not available"
            if farmland.irrigation_available is False
            else "Not specified"
        )
        land_type_record = resolve_land_type(farmland.land_type)
        land_type_label = (
            land_type_record["label_en"]
            if land_type_record
            else farmland.land_type or "not specified"
        )
        if farmland.budget_amount is None:
            budget = "Not specified"
        else:
            budget_amount = format(farmland.budget_amount, "f")
            if "." in budget_amount:
                budget_amount = budget_amount.rstrip("0").rstrip(".")
            budget = f"{budget_amount} {farmland.budget_currency or 'BDT'}"
        equipment = ", ".join(farmland.equipment or []) or "Not specified"
        if uses_bangla:
            saved_land_type = farmland.land_type or "জানা নেই"
            irrigation_bn = "আছে" if farmland.irrigation_available is True else "নেই" if farmland.irrigation_available is False else "জানা নেই"
            budget_bn = "জানা নেই" if farmland.budget_amount is None else budget
            equipment_bn = ", ".join(farmland.equipment or []) or "জানা নেই"
            return (
                f"{farmland.name} খামারের সংরক্ষিত তথ্য: মাটি {farmland.soil_type or 'জানা নেই'}; "
                f"জমির ধরন {saved_land_type}; সেচ {irrigation_bn}; পানির উৎস {farmland.water_source or 'জানা নেই'}; "
                f"বাজেট {budget_bn}; সরঞ্জাম {equipment_bn}।"
            )
        return (
            f"Saved resources for {farmland.name}: soil type {farmland.soil_type or 'not specified'}; "
            f"land type {land_type_label}; irrigation {irrigation}; "
            f"water source {farmland.water_source or 'not specified'}; budget {budget}; "
            f"equipment {equipment}."
        )
    elif intent == "weather_inquiry":
        if ctx.recent_weather_alerts:
            alert = ctx.recent_weather_alerts[0]
            if uses_bangla:
                return (
                    f"{ctx.farmland.name} খামারের আবহাওয়া সতর্কতা: {alert.title} — {alert.message}. "
                    f"পরামর্শ: {alert.recommended_action or 'ক্ষেতের অবস্থা পর্যবেক্ষণ করুন।'}"
                )
            return f"Weather Alert for {ctx.farmland.name}: {alert.title} — {alert.message}. Recommended action: {alert.recommended_action or 'Monitor field conditions.'}"
        if uses_bangla:
            return f"{ctx.farmland.name} খামারের আপডেটেড পূর্বাভাস Weather & Alerts ট্যাবে দেখুন।"
        return f"Weather conditions for {ctx.farmland.name} are being tracked. Check the Weather & Alerts tab for upcoming rainfall and temperature trends."
    elif intent == "task_inquiry":
        if ctx.pending_tasks:
            tasks_list = ", ".join(t.title for t in ctx.pending_tasks[:3])
            if uses_bangla:
                return f"{crop_name} ফসলের জন্য সামনে থাকা কাজ: {tasks_list}। Tasks ট্যাবে এগুলোর অগ্রগতি দেখুন।"
            if ctx.active_crop and ctx.growth_stage:
                task_context = f"For the {stage_name} stage of {crop_name}"
            elif ctx.active_crop:
                task_context = f"For {crop_name}"
            else:
                task_context = "Your upcoming farm tasks"
            return f"{task_context} include: {tasks_list}. You can mark them completed in the Tasks tab."
        if not ctx.active_season:
            if uses_bangla:
                return "এই খামারে এখন কোনো সক্রিয় মৌসুম নেই, তাই মৌসুমভিত্তিক কাজও নির্ধারিত হয়নি। Crop Advisor থেকে মৌসুম শুরু করুন।"
            return (
                "There is no active season for this farm, so no season tasks are scheduled yet. "
                "Start a season in Crop Advisor to create its task plan."
            )
        if not ctx.active_crop:
            if uses_bangla:
                return "সক্রিয় মৌসুমে এখনো কোনো ফসল যুক্ত নেই। Crop Advisor-এ মৌসুমের তথ্য দেখুন।"
            return (
                "No crop is linked to this active season yet, so I cannot match tasks to a crop. "
                "Check the season details in Crop Advisor."
            )
        if not ctx.growth_stage:
            if uses_bangla:
                return f"{crop_name} ফসলের বর্তমান ধাপ নির্ধারিত নয়। ধাপটি যোগ করলে পর্যায়ভিত্তিক কাজ দেখাতে পারব।"
            return (
                f"There are no urgent tasks pending for {crop_name}. "
                "Select the current growth stage in Crop Advisor to get stage-specific guidance."
            )
        if uses_bangla:
            return f"{crop_name} ফসলের {stage_name} পর্যায়ে এখন জরুরি কোনো কাজ নেই। জমির আর্দ্রতা ও আগাছা নিয়মিত দেখুন।"
        return f"No urgent tasks pending for {crop_name} in the {stage_name} stage. Keep monitoring moisture and weed growth."
    elif intent == "crop_advice":
        if uses_bangla:
            return f"মাটি ({ctx.farmland.soil_type or 'তথ্য নেই'}) ও সেচের তথ্য ধরে উপযুক্ত ফসল Crop Advisor ট্যাবে দেখুন।"
        return (
            f"Based on your soil ({ctx.farmland.soil_type or 'local conditions'}) and irrigation setup, "
            "explore the Crop Advisor tab to view suitable crops and full seasonal plans."
        )
    else:
        if uses_bangla:
            if ctx.active_crop and ctx.growth_stage:
                farm_context = f"এখন {crop_name} ফসলের {stage_name} পর্যায় চলছে।"
            elif ctx.active_crop:
                farm_context = f"এই খামারে {crop_name} ফসল আছে, তবে বর্তমান বৃদ্ধির ধাপ নির্ধারিত হয়নি।"
            else:
                farm_context = f"{ctx.farmland.name} খামারে এখনো কোনো সক্রিয় ফসল বা বৃদ্ধির ধাপ নেই।"
            return f"আমি {ctx.farmland.name} খামারের সহায়ক। {farm_context} সেচ, সার, রোগ বা নির্ধারিত কাজ নিয়ে জিজ্ঞাসা করুন।"
        if ctx.active_crop and ctx.growth_stage:
            farm_context = f"Your active crop is {crop_name} in the {stage_name} stage."
        elif ctx.active_crop:
            farm_context = (
                f"Your active crop is {crop_name}, but its growth stage has not been set yet."
            )
        else:
            farm_context = (
                f"No crop or growth stage is set for {ctx.farmland.name} yet. "
                "Start a season in Crop Advisor, and I can tailor advice to that crop."
            )
        return (
            f"Hello! I am your assistant for {ctx.farmland.name}. {farm_context} "
            "Let me know if you need help with irrigation, fertilizer timing, pest management, or upcoming tasks."
        )


def handle_farmer_message(
    db: Session,
    farmland_id: UUID,
    farmer_id: UUID,
    conversation_id: UUID,
    message_text: str,
    attachment_key: str | None = None,
    client_request_id: UUID | None = None,
) -> ChatResponse:
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.farmland_id == farmland_id,
            Conversation.farmer_id == farmer_id,
        )
    )
    if conversation is None:
        raise ValueError("Conversation not found or access denied")

    try:
        ctx = aggregate_farmland_context(db, farmland_id, farmer_id)
        intent = classify_intent(message_text)
        context_summary = FarmContextSummary(
            farmland_name=ctx.farmland.name,
            location=ctx.farmland.district,
            soil_type=ctx.farmland.soil_type,
            irrigation="Available" if ctx.farmland.irrigation_available else "Not available",
            active_crop=ctx.active_crop.name if ctx.active_crop else None,
            growth_stage=ctx.growth_stage.name if ctx.growth_stage else None,
            pending_tasks_count=len(ctx.pending_tasks),
            open_problems_count=len(ctx.open_problems),
            active_weather_alerts_count=len(ctx.recent_weather_alerts),
            onboarding_complete=len(ctx.missing_onboarding_fields) == 0,
            next_onboarding_question=f"Please provide your {ctx.missing_onboarding_fields[0]}"
            if ctx.missing_onboarding_fields
            else None,
        )

        # Reuse the saved pair when a browser retries after losing a response.
        if client_request_id is not None:
            request_key = str(client_request_id)
            request_filter = ChatMessage.metadata_json["client_request_id"].as_string() == request_key
            existing_farmer_message = db.scalar(
                select(ChatMessage)
                .where(
                    ChatMessage.conversation_id == conversation.id,
                    ChatMessage.sender_type == "farmer",
                    request_filter,
                )
                .limit(1)
            )
            existing_assistant_message = db.scalar(
                select(ChatMessage)
                .where(
                    ChatMessage.conversation_id == conversation.id,
                    ChatMessage.sender_type == "assistant",
                    request_filter,
                )
                .limit(1)
            )
            if existing_farmer_message is not None and existing_assistant_message is not None:
                saved_intent = (existing_farmer_message.metadata_json or {}).get("intent")
                if saved_intent in {
                    "resource_inquiry",
                    "task_inquiry",
                    "weather_inquiry",
                    "disease_inquiry",
                    "crop_advice",
                    "onboarding_help",
                    "general_qa",
                }:
                    intent = saved_intent
                return ChatResponse(
                    conversation_id=conversation.id,
                    farmer_message=ChatMessageRead.model_validate(existing_farmer_message),
                    assistant_message=ChatMessageRead.model_validate(existing_assistant_message),
                    intent=intent,
                    context_summary=context_summary,
                    suggested_actions=_suggested_actions(intent),
                )

        farmer_metadata = {
            "intent": intent,
            "parsed_measurements": extract_measurements(message_text),
        }
        parsed_date = parse_bangla_date(message_text)
        if parsed_date is not None:
            farmer_metadata["parsed_date"] = parsed_date.isoformat()
        if normalize_bengali_digits(message_text) != message_text:
            farmer_metadata["normalized_digits"] = normalize_bengali_digits(message_text)
        if client_request_id is not None:
            farmer_metadata["client_request_id"] = str(client_request_id)
        farmer_msg = ChatMessage(
            conversation_id=conversation.id,
            sender_type="farmer",
            message=message_text,
            message_type="image" if attachment_key else "text",
            attachment_key=attachment_key,
            metadata_json=farmer_metadata,
        )
        db.add(farmer_msg)
        db.flush()

        history = list(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.conversation_id == conversation.id)
                .order_by(ChatMessage.created_at.asc())
            ).all()
        )
        system_prompt = build_system_prompt(ctx)
        if any("\u0980" <= character <= "\u09ff" for character in message_text):
            system_prompt += (
                "\n\nThe farmer wrote in Bengali. Reply in concise, natural Bangla. "
                "Use the parsed date and measurement values only as interpretations of the farmer's words; "
                "ask a short clarification when a date or unit is ambiguous. Never treat a parsed value as a confirmed farm update."
            )
        reply_text = generate_gemini_reply(system_prompt, history, message_text)
        if not reply_text:
            reply_text = generate_fallback_reply(intent, ctx, message_text)

        assistant_metadata = {"intent": intent, "model": settings.GEMINI_MODEL}
        if client_request_id is not None:
            assistant_metadata["client_request_id"] = str(client_request_id)
        assistant_msg = ChatMessage(
            conversation_id=conversation.id,
            sender_type="assistant",
            message=reply_text,
            message_type="text",
            metadata_json=assistant_metadata,
        )
        db.add(assistant_msg)

        default_titles = {"New conversation", "Chat", "New chat"}
        if not conversation.title or conversation.title in default_titles:
            short_title = message_text.strip().replace("\n", " ")
            conversation.title = (
                short_title[:40] + "..." if len(short_title) > 40 else short_title
            )

        db.commit()
        db.refresh(farmer_msg)
        db.refresh(assistant_msg)
    except Exception:
        db.rollback()
        raise

    return ChatResponse(
        conversation_id=conversation.id,
        farmer_message=ChatMessageRead.model_validate(farmer_msg),
        assistant_message=ChatMessageRead.model_validate(assistant_msg),
        intent=intent,
        context_summary=context_summary,
        suggested_actions=_suggested_actions(intent),
    )

def _suggested_actions(intent: ChatIntent) -> list[str]:
    if intent == "disease_inquiry":
        return ["Upload photo in Crop Health"]
    if intent == "task_inquiry":
        return ["View Season Tasks"]
    if intent == "weather_inquiry":
        return ["Check Weather Alerts"]
    return []
