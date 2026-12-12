import React from 'react';
import { StyleSheet, View } from 'react-native';
import Svg, { Defs, LinearGradient, Rect, Stop } from 'react-native-svg';
import { FarmScene, SCENE, SceneVariant } from './FarmScene';

/** Illustrated scene with a soft fade into the page colour and an overlay slot for titles/buttons. */
export function SceneHeader({ variant = 'banner', children, fade = SCENE.paper }: { variant?: SceneVariant; children?: React.ReactNode; fade?: string }) {
  return (
    <View style={styles.wrap}>
      <FarmScene variant={variant} />
      <View pointerEvents="none" style={styles.fade}>
        <Svg width="100%" height="100%" preserveAspectRatio="none" viewBox="0 0 10 10">
          <Defs><LinearGradient id="f" x1="0" y1="0" x2="0" y2="1"><Stop offset="0" stopColor={fade} stopOpacity="0" /><Stop offset="1" stopColor={fade} stopOpacity="1" /></LinearGradient></Defs>
          <Rect width="10" height="10" fill="url(#f)" />
        </Svg>
      </View>
      {children ? <View style={styles.overlay}>{children}</View> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { width: '100%' },
  fade: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 28 },
  overlay: { ...StyleSheet.absoluteFill },
});
