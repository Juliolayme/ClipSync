// The live picture of the camera, which reads the QR codes in it
// (android/…/scan). It only shows the picture: ScanScreen.js asks for the
// permission first and says what to do.
import {NativeModules, requireNativeComponent} from 'react-native';

const NativeScanner = requireNativeComponent('CodeScannerView');

export const hasCamera = () => NativeModules.CodeScanner.hasCameraSync();

// onCode(text)     every code in the picture, about once a second while it stays there
// onReady({torch}) the picture is there; torch says whether there is a light
// onFailed()       the camera cannot be used; it is tried again when the app comes back
export default function CodeScanner({torch = false, onCode, onReady, onFailed, style}) {
  return (
    <NativeScanner
      style={style}
      torch={torch}
      onCodeRead={({nativeEvent}) => onCode(nativeEvent.text)}
      onCameraReady={({nativeEvent}) => onReady?.({torch: nativeEvent.torch})}
      onCameraFailed={() => onFailed?.()}
    />
  );
}
