// Building blocks shared by every screen. Heights are minimums, never fixed,
// so larger system text makes a control taller instead of cutting it off.
import {useEffect, useRef} from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from 'react-native';
import Icon from './Icon';
import {useT} from '../I18n';
import {RADIUS, TOUCH, useTheme} from '../theme';

export function Screen({children, style, view}) {
  const theme = useTheme();
  return (
    <ScrollView
      ref={view}
      style={{backgroundColor: theme.bg}}
      contentContainerStyle={[styles.screen, style]}
      keyboardShouldPersistTaps="handled"
    >
      {children}
    </ScrollView>
  );
}

// `view` gets the text itself, to move the screen reader there.
export function Heading({children, level = 'title', style, view}) {
  const theme = useTheme();
  return (
    <Text
      ref={view}
      accessibilityRole="header"
      style={[level === 'title' ? styles.title : styles.section, {color: theme.text}, style]}
    >
      {children}
    </Text>
  );
}

export function Body({children, muted, color, style, ...props}) {
  const theme = useTheme();
  return (
    <Text style={[styles.body, {color: color || (muted ? theme.muted : theme.text)}, style]} {...props}>
      {children}
    </Text>
  );
}

export function Small({children, color, style, ...props}) {
  const theme = useTheme();
  return (
    <Text style={[styles.small, {color: color || theme.muted}, style]} {...props}>
      {children}
    </Text>
  );
}

export function Card({title, children, style}) {
  const theme = useTheme();
  return (
    <View style={[styles.card, {backgroundColor: theme.surface, borderColor: theme.border}, style]}>
      {title != null && <Heading level="section" style={styles.cardTitle}>{title}</Heading>}
      {children}
    </View>
  );
}

// kind: 'accent' (at most one on a screen), 'plain' or 'danger'.
export function Button({label, onPress, kind = 'plain', busy = false, disabled = false, style, ...props}) {
  const theme = useTheme();
  const accent = kind === 'accent';
  const color = accent ? theme.onAccent : kind === 'danger' ? theme.danger : theme.link;
  const off = disabled || busy;
  return (
    <Pressable
      accessibilityRole="button"
      // Without its own label, "busy" would replace the text for screen readers.
      accessibilityLabel={label}
      accessibilityState={{disabled: off}}
      disabled={off}
      onPress={onPress}
      android_ripple={{color: theme.hover}}
      style={[
        styles.button,
        {
          backgroundColor: accent ? theme.accent : theme.surface,
          borderColor: accent ? theme.accent : theme.border,
        },
        off && styles.off,
        style,
      ]}
      {...props}
    >
      {busy && <ActivityIndicator color={color} style={styles.buttonSpinner} />}
      <Text style={[styles.buttonText, {color}]}>{label}</Text>
    </Pressable>
  );
}

// A quieter action inside a card or at the end of a form.
export function TextButton({label, onPress, danger, disabled, icon, style, ...props}) {
  const theme = useTheme();
  const color = danger ? theme.danger : theme.link;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{disabled: !!disabled}}
      disabled={disabled}
      onPress={onPress}
      android_ripple={{color: theme.hover}}
      style={[styles.textButton, disabled && styles.off, style]}
      {...props}
    >
      <Text style={[styles.buttonText, styles.textButtonLabel, {color}]}>{label}</Text>
      {icon && <Icon name={icon} color={color} size={20} />}
    </Pressable>
  );
}

export function IconButton({icon, label, onPress, color, disabled, ...props}) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityState={{disabled: !!disabled}}
      disabled={disabled}
      onPress={onPress}
      android_ripple={{color: theme.hover, borderless: true, radius: 24}}
      style={[styles.iconButton, disabled && styles.off]}
      {...props}
    >
      <Icon name={icon} color={color || theme.muted} />
    </Pressable>
  );
}

// A labelled text box. `trailing` sits inside the box, like show/hide. `tall`
// has room for several lines.
export function Field({label, help, error, trailing, inputRef, editable = true, tall = false, ...props}) {
  const theme = useTheme();
  return (
    <View style={styles.field}>
      <Text style={[styles.label, {color: theme.text}]}>{label}</Text>
      <View style={[
        styles.inputBox,
        {backgroundColor: theme.inset, borderColor: error ? theme.danger : theme.border},
      ]}>
        <TextInput
          ref={inputRef}
          accessibilityLabel={label}
          editable={editable}
          placeholderTextColor={theme.muted}
          selectionColor={theme.link}
          multiline={tall}
          style={[styles.input, tall && styles.tall, {color: theme.text}]}
          {...props}
        />
        {trailing}
      </View>
      {!!error && <Small color={theme.danger} accessibilityRole="alert" style={styles.help}>{error}</Small>}
      {!!help && <Small style={styles.help}>{help}</Small>}
    </View>
  );
}

// The parts of one screen, of which one is shown. tabs: [[name, label], …]
export function Tabs({label, tab, tabs, onChange}) {
  const theme = useTheme();
  return (
    <View accessibilityRole="tablist" accessibilityLabel={label} style={styles.tabs}>
      {tabs.map(([name, text]) => {
        const selected = name === tab;
        return (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityState={{selected}}
            accessibilityLabel={text}
            onPress={() => onChange(name)}
            android_ripple={{color: theme.hover}}
            style={[styles.tab, {borderBottomColor: selected ? theme.link : theme.border}]}
          >
            <Text style={[styles.tabText, {color: selected ? theme.link : theme.muted}]}>{text}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

// The heading and not a button, so that nobody agrees without having heard the question.
export const useSpokenFirst = () => {
  const heading = useRef(null);
  useEffect(() => {
    if (heading.current) AccessibilityInfo.sendAccessibilityEvent(heading.current, 'focus');
  }, []);
  return heading;
};

// The top of a page that lies over another one.
export function PageHeader({title, view, onBack}) {
  const theme = useTheme();
  const t = useT();
  return (
    <View style={styles.pageHeader}>
      <IconButton icon="back" label={t('common.back')} color={theme.text} onPress={onBack} />
      <Heading view={view} style={styles.pageTitle}>{title}</Heading>
    </View>
  );
}

export function SearchField({value, onChange, label, clearLabel}) {
  const theme = useTheme();
  return (
    <View style={[styles.inputBox, styles.search, {backgroundColor: theme.inset, borderColor: theme.border}]}>
      <Icon name="search" color={theme.muted} size={20} />
      <TextInput
        accessibilityLabel={label}
        placeholder={label}
        placeholderTextColor={theme.muted}
        value={value}
        onChangeText={onChange}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        style={[styles.input, styles.searchInput, {color: theme.text}]}
      />
      {value !== '' && <IconButton icon="clear" label={clearLabel} onPress={() => onChange('')} />}
    </View>
  );
}

// The whole row toggles, so the touch target is the full width.
export function SwitchRow({label, help, value, onChange, disabled}) {
  const theme = useTheme();
  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={label}
      accessibilityHint={help}
      accessibilityState={{checked: value, disabled: !!disabled}}
      disabled={disabled}
      onPress={() => onChange(!value)}
      android_ripple={{color: theme.hover}}
      style={[styles.row, disabled && styles.off]}
    >
      <View style={styles.rowText}>
        <Body>{label}</Body>
        {!!help && <Small style={styles.rowHelp}>{help}</Small>}
      </View>
      <View pointerEvents="none" importantForAccessibility="no-hide-descendants">
        <Switch
          value={value}
          disabled={disabled}
          trackColor={{false: theme.border, true: theme.accent}}
          thumbColor={value ? '#ffffff' : theme.dark ? theme.muted : '#ffffff'}
        />
      </View>
    </Pressable>
  );
}

export function Choices({label, options, value, onChange}) {
  const theme = useTheme();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={styles.choices}>
      {options.map(option => {
        const checked = option.value === value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="radio"
            accessibilityState={{checked}}
            accessibilityLabel={option.label}
            onPress={() => onChange(option.value)}
            android_ripple={{color: theme.hover}}
            style={[
              styles.choice,
              {backgroundColor: checked ? theme.hover : theme.surface, borderColor: checked ? theme.link : theme.border},
            ]}
          >
            <Text style={[styles.buttonText, {color: checked ? theme.link : theme.text}]}>{option.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

// tone: 'danger' | 'warn' | 'ok' | 'info'
export function Banner({tone = 'info', title, children, action}) {
  const theme = useTheme();
  const color = tone === 'info' ? theme.link : theme[tone];
  return (
    <View
      accessibilityLiveRegion="polite"
      style={[styles.banner, {backgroundColor: theme.surface, borderColor: theme.border, borderLeftColor: color}]}
    >
      {!!title && <Body color={color} style={styles.bannerTitle}>{title}</Body>}
      {typeof children === 'string' ? <Body>{children}</Body> : children}
      {action}
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {padding: 16, paddingBottom: 32, width: '100%', maxWidth: 640, alignSelf: 'center'},
  title: {fontSize: 20, lineHeight: 30, fontWeight: '700'},
  section: {fontSize: 16, lineHeight: 24, fontWeight: '600'},
  body: {fontSize: 14, lineHeight: 22},
  small: {fontSize: 12, lineHeight: 19},
  card: {borderWidth: 1, borderRadius: RADIUS, padding: 16, marginTop: 12},
  cardTitle: {marginBottom: 4},
  button: {
    minHeight: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 1,
    borderRadius: RADIUS,
    paddingHorizontal: 16,
    paddingVertical: 10,
    marginTop: 12,
    overflow: 'hidden',
  },
  buttonText: {fontSize: 14, lineHeight: 22, fontWeight: '600', textAlign: 'center', flexShrink: 1},
  buttonSpinner: {marginRight: 8},
  textButton: {
    minHeight: TOUCH,
    minWidth: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 10,
    paddingRight: 8,
    alignSelf: 'flex-start',
    maxWidth: '100%',
  },
  textButtonLabel: {textAlign: 'left', marginRight: 4},
  iconButton: {minWidth: TOUCH, minHeight: TOUCH, alignItems: 'center', justifyContent: 'center'},
  off: {opacity: 0.55},
  field: {marginTop: 12},
  label: {fontSize: 14, lineHeight: 22, fontWeight: '600', marginBottom: 4},
  inputBox: {flexDirection: 'row', alignItems: 'center', borderWidth: 1, borderRadius: RADIUS, minHeight: TOUCH},
  input: {flex: 1, fontSize: 14, minHeight: TOUCH, paddingHorizontal: 12, paddingVertical: 8},
  tall: {minHeight: 132, textAlignVertical: 'top'},
  tabs: {flexDirection: 'row'},
  tab: {flex: 1, minHeight: TOUCH, justifyContent: 'center', paddingHorizontal: 4, paddingVertical: 8, borderBottomWidth: 2},
  tabText: {fontSize: 14, lineHeight: 22, fontWeight: '600', textAlign: 'center'},
  pageHeader: {flexDirection: 'row', alignItems: 'center', marginLeft: -12},
  pageTitle: {flex: 1},
  search: {paddingLeft: 12, marginTop: 12},
  searchInput: {paddingHorizontal: 8},
  help: {marginTop: 4},
  row: {flexDirection: 'row', alignItems: 'center', minHeight: 56, paddingVertical: 8},
  rowText: {flex: 1, marginRight: 12},
  rowHelp: {marginTop: 2},
  choices: {flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8},
  choice: {
    minHeight: TOUCH,
    minWidth: 72,
    justifyContent: 'center',
    borderWidth: 1,
    borderRadius: RADIUS,
    paddingHorizontal: 12,
    paddingVertical: 8,
    overflow: 'hidden',
  },
  banner: {borderWidth: 1, borderLeftWidth: 4, borderRadius: RADIUS, padding: 12, marginTop: 12},
  bannerTitle: {fontWeight: '600'},
});
