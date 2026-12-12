import { useEffect, useState } from 'react';
import { AccessibilityInfo, Animated, Easing } from 'react-native';

/** True when the person asked the OS to reduce motion; scenes then stay still. */
export function useReducedMotion(): boolean {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    let active = true;
    AccessibilityInfo.isReduceMotionEnabled().then(value => { if (active) setReduced(value); }).catch(() => undefined);
    const sub = AccessibilityInfo.addEventListener('reduceMotionChanged', setReduced);
    return () => { active = false; sub.remove(); };
  }, []);
  return reduced;
}

/** A looping 0..1 value. `pingPong` runs 0→1→0 so drifting objects never jump. */
export function useLoop(durationMs: number, enabled: boolean, pingPong = false, delayMs = 0): Animated.Value {
  const [value] = useState(() => new Animated.Value(0));
  useEffect(() => {
    if (!enabled) { value.setValue(0); return undefined; }
    const forward = Animated.timing(value, { toValue: 1, duration: durationMs, easing: pingPong ? Easing.inOut(Easing.sin) : Easing.linear, useNativeDriver: true });
    const back = Animated.timing(value, { toValue: 0, duration: durationMs, easing: Easing.inOut(Easing.sin), useNativeDriver: true });
    const loop = Animated.loop(pingPong ? Animated.sequence([forward, back]) : Animated.sequence([forward, Animated.timing(value, { toValue: 0, duration: 0, useNativeDriver: true })]));
    const timer = setTimeout(() => loop.start(), delayMs);
    return () => { clearTimeout(timer); loop.stop(); };
  }, [value, durationMs, enabled, pingPong, delayMs]);
  return value;
}
