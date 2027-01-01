// A QR code drawn with plain views. Always dark on white, because many cameras
// do not read it the other way round.
import {memo, useMemo} from 'react';
import {PixelRatio, StyleSheet, View} from 'react-native';
import core from '../share/share-core';
import {encode} from '../share/qr';

const QUIET = 4; // modules of white around it, which the standard asks for

// The dark stretches of one row: [start, length].
const stretches = row => {
  const found = [];
  row.forEach((dark, x) => {
    if (!dark) return;
    if (row[x - 1]) found[found.length - 1][1] += 1;
    else found.push([x, 1]);
  });
  return found;
};

function QrPicture({text, size, label}) {
  const rows = useMemo(() => encode(core.internals.utf8(text)), [text]);
  // Whole pixels, or there would be fine lines between the parts.
  const pixel = PixelRatio.get();
  const side = Math.floor((size * pixel) / (rows.length + 2 * QUIET)) / pixel;
  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={label}
      style={[styles.paper, {padding: side * QUIET}]}
    >
      <View
        importantForAccessibility="no-hide-descendants"
        style={{width: side * rows.length, height: side * rows.length}}
      >
        {rows.flatMap((row, y) => stretches(row).map(([x, length]) => (
          <View
            key={`${x} ${y}`}
            style={[styles.dark, {left: side * x, top: side * y, width: side * length, height: side}]}
          />
        )))}
      </View>
    </View>
  );
}

export default memo(QrPicture);

const styles = StyleSheet.create({
  paper: {backgroundColor: '#ffffff', alignSelf: 'center', borderRadius: 20},
  dark: {position: 'absolute', backgroundColor: '#000000'},
});
