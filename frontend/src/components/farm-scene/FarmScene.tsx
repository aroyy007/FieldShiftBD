import React, { useState } from 'react';
import { Animated, LayoutChangeEvent, StyleSheet, View } from 'react-native';
import Svg, { Circle, Defs, Ellipse, G, LinearGradient, Path, Rect, Stop } from 'react-native-svg';
import { useLoop, useReducedMotion } from './useSceneMotion';

/**
 * Animated flat-vector farm illustration (barn, windmill, drone, farmer, drifting clouds).
 * Drawn in a 400×300 space; `variant="banner"` crops it to the lower, wider strip.
 * Motion: clouds drift, windmill spins, drone hovers, sun rays turn. All loops stop when the
 * OS "reduce motion" setting is on.
 */
export type SceneVariant = 'hero' | 'banner' | 'strip';
const W = 400;
const FRAMES: Record<SceneVariant, { y: number; h: number }> = { hero: { y: 0, h: 300 }, banner: { y: 36, h: 190 }, strip: { y: 30, h: 80 } };

export const SCENE = {
  skyTop: '#62B4F4', skyBottom: '#E3F4FC', sun: '#FFC247', hillBack: '#97D17F', hillMid: '#5EB46C', hillFront: '#3E9A5A',
  barn: '#D9534F', barnDark: '#9B2F33', soil: '#A9663C', ink: '#17303A', paper: '#F6FAF5', orange: '#F7941D', orangeDeep: '#E87A0B',
} as const;

export function FarmScene({ variant = 'hero', style }: { variant?: SceneVariant; style?: object }) {
  const reduced = useReducedMotion();
  const frame = FRAMES[variant];
  const [width, setWidth] = useState(0);
  const onLayout = (event: LayoutChangeEvent) => setWidth(event.nativeEvent.layout.width);
  const px = (x: number) => (width * x) / W; // scene x → pixels
  const place = (x: number, y: number, w: number, h: number) => ({
    position: 'absolute' as const,
    left: `${((x) / W) * 100}%` as `${number}%`, top: `${((y - frame.y) / frame.h) * 100}%` as `${number}%`,
    width: `${(w / W) * 100}%` as `${number}%`, height: `${(h / frame.h) * 100}%` as `${number}%`,
  });
  const live = !reduced;
  const cloudA = useLoop(16000, live, true), cloudB = useLoop(22000, live, true, 1200), cloudC = useLoop(19000, live, true, 600);
  const blades = useLoop(5200, live), rays = useLoop(24000, live), hover = useLoop(1900, live, true);
  const spin = (v: Animated.Value) => ({ transform: [{ rotate: v.interpolate({ inputRange: [0, 1], outputRange: ['0deg', '360deg'] }) }] });
  const drift = (v: Animated.Value, range: number) => ({ transform: [{ translateX: v.interpolate({ inputRange: [0, 1], outputRange: [px(-range), px(range)] }) }] });

  return (
    <View onLayout={onLayout} style={[{ width: '100%', aspectRatio: W / frame.h, overflow: 'hidden', backgroundColor: SCENE.skyBottom }, style]} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <Svg width="100%" height="100%" viewBox={`0 ${frame.y} ${W} ${frame.h}`} preserveAspectRatio="xMidYMid slice" style={StyleSheet.absoluteFill}>
        <Defs>
          <LinearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><Stop offset="0" stopColor={SCENE.skyTop} /><Stop offset="1" stopColor={SCENE.skyBottom} /></LinearGradient>
          <LinearGradient id="glow" x1="0" y1="0" x2="0" y2="1"><Stop offset="0" stopColor="#FFE9A8" stopOpacity="0.9" /><Stop offset="1" stopColor="#FFE9A8" stopOpacity="0" /></LinearGradient>
        </Defs>
        <Rect x="0" y="0" width={W} height="300" fill="url(#sky)" />
        <Circle cx="320" cy="62" r="46" fill="url(#glow)" />
        <Circle cx="320" cy="62" r="25" fill={SCENE.sun} />
        <Path d="M0 178 C60 140 120 150 180 172 C240 192 300 150 400 168 L400 300 L0 300 Z" fill={SCENE.hillBack} />
        <Path d="M0 205 C70 175 150 186 220 204 C290 222 350 190 400 200 L400 300 L0 300 Z" fill={SCENE.hillMid} />
        {/* barn */}
        <G>
          <Rect x="52" y="168" width="78" height="54" rx="3" fill={SCENE.barn} />
          <Path d="M46 170 L91 134 L136 170 Z" fill={SCENE.barnDark} />
          <Rect x="76" y="188" width="30" height="34" rx="2" fill="#FFF7EA" />
          <Path d="M76 188 L106 222 M106 188 L76 222" stroke={SCENE.barn} strokeWidth="3" />
          <Rect x="84" y="150" width="14" height="11" rx="2" fill="#FFF7EA" />
        </G>
        {/* windmill tower */}
        <Path d="M222 222 L228 150 L234 222 Z" fill="#F5F8F4" />
        <Path d="M0 232 C80 214 170 226 250 238 C310 246 360 232 400 236 L400 300 L0 300 Z" fill={SCENE.hillFront} />
        {/* crop rows */}
        {[0, 1, 2, 3].map(row => (
          <Path key={row} d={`M${-20 + row * 6} ${262 + row * 10} L${420 - row * 6} ${262 + row * 10}`} stroke={row % 2 ? '#7BCB7F' : '#58B86C'} strokeWidth="6" strokeLinecap="round" strokeDasharray="2 9" />
        ))}
        {variant === 'hero' ? (
          <G>
            {/* farmer */}
            <Path d="M312 300 L322 226 Q336 214 352 226 L364 300 Z" fill="#E96B4B" />
            <Circle cx="337" cy="212" r="11" fill="#3A2A25" />
            <Path d="M312 208 Q337 176 362 208 Q337 200 312 208 Z" fill="#F2C46B" />
            <Rect x="322" y="246" width="26" height="17" rx="3" fill="#EAF6FF" stroke={SCENE.ink} strokeWidth="2" />
          </G>
        ) : null}
      </Svg>

      {/* moving layers */}
      <Animated.View style={[place(30, 52, 92, 40), drift(cloudA, 22)]}><Cloud /></Animated.View>
      <Animated.View style={[place(238, 100, 70, 32), drift(cloudB, -18)]}><Cloud /></Animated.View>
      <Animated.View style={[place(150, 28, 80, 34), drift(cloudC, 26)]}><Cloud /></Animated.View>
      <Animated.View style={[place(290, 32, 60, 60), spin(rays)]}>
        <Svg width="100%" height="100%" viewBox="-30 -30 60 60">{Array.from({ length: 8 }, (_, i) => <Rect key={i} x="-2" y="-30" width="4" height="9" rx="2" fill={SCENE.sun} transform={`rotate(${i * 45})`} />)}</Svg>
      </Animated.View>
      <Animated.View style={[place(198, 106, 60, 60), spin(blades)]}>
        <Svg width="100%" height="100%" viewBox="-30 -30 60 60">
          {[0, 120, 240].map(a => <Path key={a} d="M-3 0 L0 -28 L3 0 Z" fill="#FFFFFF" stroke="#D5DED4" strokeWidth="1" transform={`rotate(${a})`} />)}
          <Circle r="4" fill={SCENE.orange} />
        </Svg>
      </Animated.View>
      {variant === 'hero' ? (
        <Animated.View style={[place(150, 126, 70, 40), { transform: [{ translateY: hover.interpolate({ inputRange: [0, 1], outputRange: [0, px(-7)] }) }] }]}>
          <Svg width="100%" height="100%" viewBox="0 0 70 40">
            <Ellipse cx="35" cy="22" rx="12" ry="8" fill="#F28B3C" />
            <Rect x="26" y="26" width="18" height="5" rx="2" fill={SCENE.ink} />
            <Path d="M23 18 L8 10 M47 18 L62 10" stroke={SCENE.ink} strokeWidth="3" strokeLinecap="round" />
            <Ellipse cx="8" cy="8" rx="9" ry="2.4" fill={SCENE.ink} opacity="0.75" />
            <Ellipse cx="62" cy="8" rx="9" ry="2.4" fill={SCENE.ink} opacity="0.75" />
            <Circle cx="35" cy="22" r="3" fill="#FFF3D6" />
          </Svg>
        </Animated.View>
      ) : null}
    </View>
  );
}

function Cloud() {
  return (
    <Svg width="100%" height="100%" viewBox="0 0 92 40">
      <Ellipse cx="30" cy="26" rx="26" ry="12" fill="#FFFFFF" /><Ellipse cx="52" cy="18" rx="22" ry="14" fill="#FFFFFF" /><Ellipse cx="68" cy="27" rx="20" ry="10" fill="#FFFFFF" />
    </Svg>
  );
}
