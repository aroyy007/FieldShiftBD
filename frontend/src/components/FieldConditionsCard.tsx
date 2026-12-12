import React, { useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, Text, View } from 'react-native';
import { apiRequest } from '../services/api-client';

type Soil = {
  recent_mean: number; latest_date: string; position: 'drier' | 'typical' | 'wetter' | null;
  percentile_vs_same_season: number | null; reference_years: number;
};
type Wrapped<T> = { state: 'available'; data: T } | { state: 'unavailable'; reason?: string };
type SoilData = { root_zone: Soil | null; surface: Soil | null; scale_note_en: string; scale_note_bn: string };
type NdviData = {
  latest: { date: string; ndvi: number; quality: string };
  direction: 'greening' | 'browning' | 'steady'; change_since_previous: number | null;
  scale_note_en: string; scale_note_bn: string;
};
export type FieldConditions = {
  location_basis: 'farm_pin' | 'district_centre'; district?: string | null;
  soil_wetness: Wrapped<SoilData>; ndvi: Wrapped<NdviData>;
};

const T = {
  title: { en: 'Field conditions (NASA)', bn: 'জমির অবস্থা (NASA)' },
  loading: { en: 'Fetching NASA data. This can take up to a minute.', bn: 'NASA-র তথ্য আনা হচ্ছে। এক মিনিট পর্যন্ত লাগতে পারে।' },
  soil: { en: 'Soil wetness (root zone)', bn: 'মাটির ভেজা ভাব (শিকড় অঞ্চল)' },
  ndvi: { en: 'Crop greenness (NDVI)', bn: 'সবুজের মাত্রা (NDVI)' },
  unavailable: { en: 'Not available right now. Try again later.', bn: 'এখন পাওয়া যাচ্ছে না। পরে আবার চেষ্টা করুন।' },
  failed: { en: 'Field conditions could not be loaded.', bn: 'জমির অবস্থা আনা যায়নি।' },
  district: { en: 'Based on the centre of your district. Save the farm location for a closer reading.', bn: 'আপনার জেলার কেন্দ্রের তথ্য। আরও কাছের তথ্যের জন্য জমির অবস্থান সংরক্ষণ করুন।' },
  drier: { en: 'Drier than usual for this time of year', bn: 'বছরের এ সময়ের তুলনায় শুকনো' },
  typical: { en: 'Typical for this time of year', bn: 'বছরের এ সময়ের মতোই' },
  wetter: { en: 'Wetter than usual for this time of year', bn: 'বছরের এ সময়ের তুলনায় ভেজা' },
  greening: { en: 'Getting greener', bn: 'সবুজ বাড়ছে' },
  browning: { en: 'Getting less green', bn: 'সবুজ কমছে' },
  steady: { en: 'Steady', bn: 'প্রায় একই' },
  marginal: { en: 'Slightly cloud-affected image', bn: 'ছবিতে সামান্য মেঘ থাকতে পারে' },
} as const;

export function FieldConditionsCard({ farmId, bn }: { farmId: string; bn: boolean }) {
  const [data, setData] = useState<FieldConditions | null>(null);
  const [failed, setFailed] = useState('');
  const l = bn ? 'bn' : 'en';
  useEffect(() => {
    let active = true;
    apiRequest<FieldConditions>(`/weather/field-conditions/${encodeURIComponent(farmId)}`)
      .then(result => { if (active) setData(result); })
      .catch(error => { if (active) setFailed(error instanceof Error ? error.message : T.failed[l]); });
    return () => { active = false; };
  }, [farmId, l]);

  const soil = data?.soil_wetness.state === 'available' ? data.soil_wetness.data : null;
  const ndvi = data?.ndvi.state === 'available' ? data.ndvi.data : null;
  return (
    <View style={styles.card} accessibilityLabel={T.title[l]}>
      <Text style={styles.title}>{T.title[l]}</Text>
      {!data && !failed ? <View style={styles.row}><ActivityIndicator color="#07543a" /><Text style={styles.muted}>{T.loading[l]}</Text></View> : null}
      {failed ? <Text style={styles.muted}>{failed}</Text> : null}
      {data ? (
        <>
          <Text style={styles.label}>{T.soil[l]}</Text>
          {soil?.root_zone ? (
            <>
              <Text style={styles.value}>{Math.round(soil.root_zone.recent_mean * 100)}%{soil.root_zone.position ? ` · ${T[soil.root_zone.position][l]}` : ''}</Text>
              <Text style={styles.muted}>{bn ? soil.scale_note_bn : soil.scale_note_en}</Text>
            </>
          ) : <Text style={styles.muted}>{T.unavailable[l]}</Text>}
          <Text style={styles.label}>{T.ndvi[l]}</Text>
          {ndvi ? (
            <>
              <Text style={styles.value}>{ndvi.latest.ndvi.toFixed(2)} · {T[ndvi.direction][l]}</Text>
              {ndvi.latest.quality === 'marginal' ? <Text style={styles.muted}>{T.marginal[l]}</Text> : null}
              <Text style={styles.muted}>{bn ? ndvi.scale_note_bn : ndvi.scale_note_en}</Text>
            </>
          ) : <Text style={styles.muted}>{T.unavailable[l]}</Text>}
          {data.location_basis === 'district_centre' ? <Text style={styles.note}>{T.district[l]}</Text> : null}
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { padding: 10, borderRadius: 15, borderWidth: 1, borderColor: '#f0eee6', backgroundColor: '#fffefa', gap: 3 },
  title: { color: '#112349', fontSize: 17, lineHeight: 21, fontWeight: '700' },
  label: { marginTop: 6, color: '#183350', fontSize: 12, fontWeight: '600' },
  value: { color: '#07543a', fontSize: 16, fontWeight: '700' },
  muted: { color: '#52677a', fontSize: 11, lineHeight: 15 },
  note: { marginTop: 6, color: '#8a5a00', fontSize: 11, lineHeight: 15 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
});
