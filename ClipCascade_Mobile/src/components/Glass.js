// The surfaces of the look. They are drawn by android/…/look: what lies on the
// page is a see-through tile, and only what floats over it is glass with a blur.
import {useEffect, useRef, useState} from 'react';
import {Animated, Easing, Pressable, requireNativeComponent, StyleSheet, View} from 'react-native';
import {has, useStill} from '../Look';
import {SHAPE, TOUCH, useTheme} from '../theme';

const NativePane = requireNativeComponent('ClipPane');
const NativeHost = requireNativeComponent('ClipGlassHost');

// kind: 'tile', 'raised', 'glass', 'accent', 'danger', 'ball' (in the colour `tone`), 'drop', 'top' or 'bottom',
// see PaneView.kt.
export function Pane({kind = 'tile', corner = SHAPE.tile, children, ...props}) {
  const {dark} = useTheme();
  return <NativePane kind={kind} corner={corner} dark={dark} {...props}>{children}</NativePane>;
}

// The wall, and everything that glass can lie over.
export function GlassHost({children, ...props}) {
  const {dark} = useTheme();
  return <NativeHost dark={dark} {...props}>{children}</NativeHost>;
}

const AnimatedPressable = Animated.createAnimatedComponent(Pressable);

// Shrinks a little under the finger. `view` gets the button itself.
export function Press({style, view, children, ...props}) {
  const still = useStill();
  const scale = useRef(new Animated.Value(1)).current;
  const go = (toValue, duration) => {
    if (still) scale.setValue(toValue);
    else Animated.timing(scale, {toValue, duration, useNativeDriver: true}).start();
  };
  return (
    <AnimatedPressable
      ref={view}
      onPressIn={() => go(0.96, 90)}
      onPressOut={() => go(1, 180)}
      style={[style, {transform: [{scale}]}]}
      {...props}
    >
      {children}
    </AnimatedPressable>
  );
}

// The drop under the chosen one of `count` parts. It slides there and goes a little too far.
export function Drop({at, count, gap = 0, corner = SHAPE.round, kind = 'raised'}) {
  const still = useStill();
  const [width, setWidth] = useState(0);
  const step = (width - 2 * gap) / count;
  const place = useRef(new Animated.Value(at)).current;
  useEffect(() => {
    if (still) place.setValue(at);
    else Animated.timing(place, {toValue: at, duration: 450, easing: Easing.bezier(0.3, 1.35, 0.45, 1), useNativeDriver: true}).start();
  }, [at, place, still]);
  return (
    <View pointerEvents="none" style={StyleSheet.absoluteFill} onLayout={({nativeEvent}) => setWidth(nativeEvent.layout.width)}>
      {width > 0 && (
        <Animated.View
          style={[styles.drop, {
            top: gap, bottom: gap, left: gap, width: step,
            transform: [{translateX: place.interpolate({inputRange: [0, 1], outputRange: [0, step]})}],
          }]}
        >
          <Pane kind={kind} corner={corner} style={styles.fill} />
        </Animated.View>
      )}
    </View>
  );
}

// A page comes in from a little below. Mount it anew for each page.
export function Enter({children, style}) {
  const still = useStill();
  const shown = useRef(new Animated.Value(still ? 1 : 0)).current;
  const [moves, setMoves] = useState(!still && has('layer'));
  useEffect(() => {
    if (still || has('noenter')) shown.setValue(1);
    else Animated.timing(shown, {toValue: 1, duration: 260, easing: Easing.out(Easing.cubic), useNativeDriver: true}).start(() => setMoves(false));
  }, [shown, still]);
  return (
    <Animated.View
      renderToHardwareTextureAndroid={moves}
      style={[style, {opacity: shown, transform: [{translateY: shown.interpolate({inputRange: [0, 1], outputRange: [12, 0]})}]}]}
    >
      {children}
    </Animated.View>
  );
}

const styles = StyleSheet.create({
  drop: {position: 'absolute', minHeight: TOUCH / 2},
  fill: {flex: 1},
});
