// A box for a password. The native side masks the last typed letter too and
// keeps the keyboard from learning the password, whether it is shown or hidden.
import {useCallback, useEffect, useRef} from 'react';
import {NativeModules, findNodeHandle} from 'react-native';
import {Field, IconButton} from './ui';
import {useT} from '../I18n';

export default function PasswordField({inputRef, visible, onVisible, ...props}) {
  const t = useT();
  const own = useRef(null);
  const field = inputRef || own;
  const applyVisibility = useCallback(() => {
    const tag = findNodeHandle(field.current);
    if (tag != null) {
      NativeModules.NativeBridgeModule.setPasswordVisibility(tag, visible).catch(() => {});
    }
  }, [field, visible]);
  useEffect(applyVisibility, [applyVisibility]);
  return (
    <Field
      inputRef={field}
      onLayout={applyVisibility}
      // Keep password keyboard semantics even when native code reveals the text.
      secureTextEntry
      autoCapitalize="none"
      autoCorrect={false}
      spellCheck={false}
      autoComplete="off"
      importantForAutofill="no"
      trailing={onVisible && (
        <IconButton
          icon={visible ? 'hide' : 'show'}
          label={visible ? t('login.hide') : t('login.show')}
          onPress={() => onVisible(!visible)}
        />
      )}
      {...props}
    />
  );
}
