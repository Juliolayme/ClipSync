// Building blocks shared by every screen, in the look of docs/v1/ui/LOOK.md.
// Heights are minimums, never fixed, so larger system text makes a control
// taller instead of cutting it off.
import {Fragment, useEffect, useRef, useState} from 'react';
import {
  AccessibilityInfo,
  ActivityIndicator,
  Animated,
  AppState,
  Easing,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from 'react-native';
import {Drop, Pane, Press} from './Glass';
import Icon from './Icon';
import {useT} from '../I18n';
import {usePageEnd, useStill} from '../Look';
import {FONT, RADIUS, SHAPE, TOUCH, useTheme} from '../theme';

const END = 28; // below the last thing on a page

// For lists: the same room as on a Screen.
export const usePageStyle = () => {
  const end = usePageEnd();
  return [styles.screen, {paddingBottom: end + END}];
};

export function Screen({children, style, view}) {
  const page = usePageStyle();
  return (
    <ScrollView
      ref={view}
      contentContainerStyle={[page, style]}
      keyboardShouldPersistTaps="handled"
    >
      {children}
    </ScrollView>
  );
}

const LEVELS = ['title', 'page', 'card', 'sheet', 'section'];

// level: 'title' of a tab, 'page' beside a way back, 'card', 'sheet' or 'section'.
// `view` gets the text itself, to move the screen reader there.
export function Heading({children, level = 'title', style, view, ...props}) {
  const theme = useTheme();
  return (
    <Text
      ref={view}
      accessibilityRole="header"
      style={[styles.letters, styles[LEVELS.includes(level) ? level : 'title'], {color: theme.text}, style]}
      {...props}
    >
      {children}
    </Text>
  );
}

export function Body({children, muted, color, style, ...props}) {
  const theme = useTheme();
  return (
    <Text style={[styles.letters, styles.body, {color: color || (muted ? theme.muted : theme.text)}, style]} {...props}>
      {children}
    </Text>
  );
}

export function Small({children, color, style, ...props}) {
  const theme = useTheme();
  return (
    <Text style={[styles.letters, styles.small, {color: color || theme.muted}, style]} {...props}>
      {children}
    </Text>
  );
}

// The title stands above the tile, as in the mock-up.
export function Card({title, children, style}) {
  return (
    <View style={style}>
      {title != null && <Heading level="section" style={styles.cardTitle}>{title}</Heading>}
      <Pane corner={SHAPE.card} style={[styles.card, title == null && styles.cardAlone]}>{children}</Pane>
    </View>
  );
}

// Rows below each other in one tile, with a line between them.
export function Group({title, children}) {
  const theme = useTheme();
  const rows = (Array.isArray(children) ? children.flat() : [children]).filter(Boolean);
  return (
    <View>
      {title != null && <Heading level="section" style={styles.cardTitle}>{title}</Heading>}
      <Pane corner={SHAPE.card} style={title == null && styles.cardAlone}>
        {rows.map((row, index) => (
          <Fragment key={row.key ?? index}>
            {index > 0 && <View style={[styles.line, {backgroundColor: theme.border}]} />}
            {row}
          </Fragment>
        ))}
      </Pane>
    </View>
  );
}

// An icon in a small box of its own.
export function Kind({icon, color, tone, size = 40}) {
  const theme = useTheme();
  return (
    <View style={[styles.kind, {width: size, height: size, borderRadius: size / 3, backgroundColor: tone || theme.kind}]}>
      <Icon name={icon} color={color || theme.link} size={22} />
    </View>
  );
}

// kind: 'accent' (at most one on a screen), 'plain' or 'danger'.
export function Button({label, onPress, kind = 'plain', icon, busy = false, disabled = false, style, ...props}) {
  const theme = useTheme();
  const accent = kind === 'accent';
  const color = accent ? theme.onAccent : kind === 'danger' ? theme.danger : theme.text;
  const off = disabled || busy;
  return (
    <Press
      accessibilityRole="button"
      // Without its own label, "busy" would replace the text for screen readers.
      accessibilityLabel={label}
      accessibilityState={{disabled: off}}
      disabled={off}
      onPress={onPress}
      style={[styles.button, off && styles.off, style]}
      {...props}
    >
      <Pane kind={accent ? 'accent' : 'raised'} corner={SHAPE.round} flat={off} style={styles.buttonPane}>
        {busy ? <ActivityIndicator color={color} style={styles.before} />
          : icon && <View style={styles.before}><Icon name={icon} color={accent ? color : theme.link} size={20} /></View>}
        <Text style={[styles.letters, styles.buttonText, {color}]}>{label}</Text>
      </Pane>
    </Press>
  );
}

// A large button with a line of explanation, for what people come for.
export function BigButton({label, help, icon, onPress, accent = false, busy = false, disabled = false, style, ...props}) {
  const theme = useTheme();
  const off = disabled || busy;
  const color = accent ? theme.onAccent : theme.text;
  return (
    <Press
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={help}
      accessibilityState={{disabled: off}}
      disabled={off}
      onPress={onPress}
      style={[styles.button, off && styles.off, style]}
      {...props}
    >
      <Pane kind={accent ? 'accent' : 'tile'} corner={SHAPE.card} flat={off} style={styles.big}>
        <View style={styles.bigIcon}>
          {busy ? <ActivityIndicator color={color} /> : <Icon name={icon} color={accent ? color : theme.link} size={25} />}
        </View>
        <View style={styles.rowText}>
          <Text style={[styles.letters, styles.bigText, {color}]}>{label}</Text>
          {!!help && <Small color={accent ? color : theme.muted}>{help}</Small>}
        </View>
      </Pane>
    </Press>
  );
}

// Two buttons beside each other, or below when there is no room for that.
export function Pair({children}) {
  return <View style={styles.pair}>{children.map((child, index) => <View key={index} style={styles.half}>{child}</View>)}</View>;
}

// A quieter action inside a card or at the end of a form. `onWall`: outside of any tile. Then it gets
// one of its own, because the wall is too deep in places for words in colour.
export function TextButton({label, onPress, danger, muted, disabled, icon, onWall = false, style, ...props}) {
  const theme = useTheme();
  const color = danger ? theme.danger : muted ? theme.muted : theme.link;
  return (
    <Press
      accessibilityRole="button"
      accessibilityState={{disabled: !!disabled}}
      disabled={disabled}
      onPress={onPress}
      style={[styles.textButton, onWall && styles.onWall, disabled && styles.off, style]}
      {...props}
    >
      {onWall && <Pane corner={SHAPE.round} style={StyleSheet.absoluteFill} />}
      <Text style={[styles.letters, styles.buttonText, styles.textButtonLabel, {color}]}>{label}</Text>
      {icon && <Icon name={icon} color={color} size={18} />}
    </Press>
  );
}

// `view` gets the button itself, to move the screen reader there. `round`: on a tile of its own.
// Every row of a list has two of these, so only the round one, on a tile of its own, moves under the finger.
export function IconButton({icon, label, onPress, color, disabled, round = false, size, view, ...props}) {
  const theme = useTheme();
  const picture = <Icon name={icon} color={color || theme.muted} size={size ?? (round ? 24 : 22)} />;
  const button = {
    accessibilityRole: 'button',
    accessibilityLabel: label,
    accessibilityState: {disabled: !!disabled},
    disabled,
    onPress,
    style: [styles.iconButton, disabled && styles.off],
    ...props,
  };
  if (round) return <Press view={view} {...button}><Pane corner={SHAPE.round} style={styles.round}>{picture}</Pane></Press>;
  return <Pressable ref={view} android_ripple={{color: theme.hover, borderless: true, radius: 24}} {...button}>{picture}</Pressable>;
}

// One line of a group or of a sheet, that leads somewhere or does something.
export function RowButton({label, help, icon, danger, more = false, busy = false, disabled = false, onPress, children, ...props}) {
  const theme = useTheme();
  const off = disabled || busy;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={help}
      accessibilityState={{disabled: off}}
      disabled={off}
      onPress={onPress}
      android_ripple={{color: theme.hover}}
      style={[styles.row, off && styles.off]}
      {...props}
    >
      {busy ? <View style={styles.rowSpinner}><ActivityIndicator color={theme.link} /></View>
        : icon && <Kind icon={icon} color={danger ? theme.danger : undefined} />}
      <View style={styles.rowText}>
        <Text style={[styles.letters, styles.body, styles.medium, {color: danger ? theme.danger : theme.text}]}>{label}</Text>
        {!!help && <Small>{help}</Small>}
        {children}
      </View>
      {more && <Icon name="chevron" color={theme.muted} size={20} />}
    </Pressable>
  );
}

// What belongs into a group and is no button itself: words, and smaller actions below them.
// `accessible`, when there are only words: a screen reader says them in one go.
export function RowBlock({icon, label, help, children, style, ...props}) {
  return (
    <View style={[styles.row, styles.block, style]} {...props}>
      {icon && <Kind icon={icon} />}
      <View style={styles.rowText}>
        {!!label && <Body style={styles.medium}>{label}</Body>}
        {!!help && <Small>{help}</Small>}
        {children}
      </View>
    </View>
  );
}

// A labelled text box. `trailing` sits inside the box, like show/hide. `tall`
// has room for several lines.
export function Field({label, help, error, trailing, inputRef, editable = true, tall = false, onFocus, onBlur, ...props}) {
  const theme = useTheme();
  const [focused, setFocused] = useState(false);
  return (
    <View style={styles.field}>
      <Text style={[styles.letters, styles.label, {color: theme.text}]}>{label}</Text>
      <View style={[
        styles.inputBox,
        {backgroundColor: theme.inset, borderColor: error ? theme.danger : focused ? theme.link : 'transparent'},
      ]}>
        <TextInput
          ref={inputRef}
          accessibilityLabel={label}
          editable={editable}
          placeholderTextColor={theme.muted}
          selectionColor={theme.link}
          multiline={tall}
          style={[styles.letters, styles.input, tall && styles.tall, {color: theme.text}]}
          onFocus={event => {
            setFocused(true);
            onFocus?.(event);
          }}
          onBlur={event => {
            setFocused(false);
            onBlur?.(event);
          }}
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
    <View accessibilityRole="tablist" accessibilityLabel={label} style={[styles.tabs, {backgroundColor: theme.inset}]}>
      <Drop at={Math.max(0, tabs.findIndex(([name]) => name === tab))} count={tabs.length} gap={3} corner={SHAPE.tile} />
      {tabs.map(([name, text]) => {
        const selected = name === tab;
        return (
          <Pressable
            key={name}
            accessibilityRole="tab"
            accessibilityState={{selected}}
            accessibilityLabel={text}
            onPress={() => onChange(name)}
            style={styles.tab}
          >
            <Text style={[styles.letters, styles.tabText, {color: selected ? theme.text : theme.muted}]}>{text}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

let spoken = 0;
// How many headings the screen reader was sent to, see SheetHost.
export const spokenSoFar = () => spoken;

// The heading and not a button, so that nobody agrees without having heard the question.
export const useSpokenFirst = () => {
  const heading = useRef(null);
  useEffect(() => {
    spoken += 1;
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
      <IconButton round icon="back" label={t('common.back')} color={theme.text} onPress={onBack} />
      <Heading level="page" view={view} style={styles.pageTitle}>{title}</Heading>
    </View>
  );
}

export function SearchField({value, onChange, label, clearLabel}) {
  const theme = useTheme();
  const [focused, setFocused] = useState(false);
  const box = useRef(null);
  // Or Android opens the keyboard again when the person comes back, and the tabs make room for it.
  useEffect(() => {
    const subscription = AppState.addEventListener('change', state => { if (state === 'background') box.current?.blur(); });
    return () => subscription.remove();
  }, []);
  return (
    <Pane corner={SHAPE.round} style={styles.search}>
      {focused && <View pointerEvents="none" style={[StyleSheet.absoluteFill, styles.searchRing, {borderColor: theme.link}]} />}
      <Icon name="search" color={theme.muted} size={20} />
      <TextInput
        ref={box}
        accessibilityLabel={label}
        placeholder={label}
        placeholderTextColor={theme.muted}
        selectionColor={theme.link}
        value={value}
        onChangeText={onChange}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        autoCapitalize="none"
        autoCorrect={false}
        returnKeyType="search"
        style={[styles.letters, styles.input, styles.searchInput, {color: theme.text}]}
      />
      {value !== '' && <IconButton icon="clear" label={clearLabel} onPress={() => onChange('')} />}
    </Pane>
  );
}

function Toggle({on}) {
  const theme = useTheme();
  const still = useStill();
  const place = useRef(new Animated.Value(on ? 20 : 0)).current;
  useEffect(() => {
    const toValue = on ? 20 : 0;
    if (still) place.setValue(toValue);
    else Animated.timing(place, {toValue, duration: 320, easing: Easing.bezier(0.3, 1.4, 0.5, 1), useNativeDriver: true}).start();
  }, [on, place, still]);
  return (
    <View style={[styles.toggle, {backgroundColor: on ? theme.accent : theme.switchOff}]}>
      <Animated.View style={[styles.knob, {transform: [{translateX: still ? (on ? 20 : 0) : place}]}]} />
    </View>
  );
}

// The whole row toggles, so the touch target is the full width.
export function SwitchRow({label, help, icon, value, onChange, disabled}) {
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
      {icon && <Kind icon={icon} />}
      <View style={styles.rowText}>
        <Body style={styles.medium}>{label}</Body>
        {!!help && <Small>{help}</Small>}
      </View>
      <Toggle on={value} />
    </Pressable>
  );
}

// The ground of something round that can be pressed. A view of its own: Android went on drawing the colours from before
// when they belonged to the pressable itself and the theme or the language changed.
export const Fill = ({color, ring, corner = SHAPE.round}) => (
  <View
    key={`${color} ${ring}`}
    pointerEvents="none"
    style={[StyleSheet.absoluteFill, {backgroundColor: color, borderRadius: corner, borderWidth: ring ? 2 : 0, borderColor: ring || 'transparent'}]}
  />
);

export function Choices({label, options, value, onChange}) {
  const theme = useTheme();
  return (
    <View accessibilityRole="radiogroup" accessibilityLabel={label} style={styles.choices}>
      {options.map(option => {
        const checked = option.value === value;
        return (
          <Press
            key={option.value}
            accessibilityRole="radio"
            accessibilityState={{checked}}
            accessibilityLabel={option.label}
            onPress={() => onChange(option.value)}
            style={styles.choice}
          >
            <Fill color={checked ? theme.raised : theme.inset} ring={checked && theme.link} />
            <Text style={[styles.letters, styles.buttonText, {color: checked && !theme.dark ? theme.link : theme.text}]}>{option.label}</Text>
          </Press>
        );
      })}
    </View>
  );
}

const TONE_ICONS = {danger: 'alert', warn: 'alert', ok: 'check', info: 'bell'};

// tone: 'danger' | 'warn' | 'ok' | 'info'
export function Banner({tone = 'info', title, children, action}) {
  const theme = useTheme();
  const color = tone === 'info' ? theme.link : theme[tone];
  return (
    <View accessibilityLiveRegion="polite" style={styles.banner}>
      <Pane kind="raised" corner={SHAPE.tile} style={styles.bannerPane}>
        <View style={styles.bannerIcon}><Icon name={TONE_ICONS[tone]} color={color} size={22} /></View>
        <View style={styles.rowText}>
          {!!title && <Body color={color} style={styles.strong}>{title}</Body>}
          {typeof children === 'string' ? <Body>{children}</Body> : children}
          {action}
        </View>
      </Pane>
    </View>
  );
}

// A number to compare with the one on another device.
export function BigNumber({number}) {
  return (
    <Pane kind="raised" corner={SHAPE.round} style={styles.numberPane}>
      <Body accessibilityLabel={number.split('').join(' ')} accessibilityLiveRegion="polite" style={styles.number}>{number}</Body>
    </Pane>
  );
}

// Something that takes a moment and cannot show its shape.
export function Waiting({text, color}) {
  const theme = useTheme();
  return (
    <View accessibilityLiveRegion="polite" style={styles.waiting}>
      <ActivityIndicator color={color || theme.link} />
      <Body muted style={styles.waitingText}>{text}</Body>
    </View>
  );
}

// An empty page, or one that could not be read: what it is, and what to do next.
export function Nothing({icon, title, text, children}) {
  const theme = useTheme();
  return (
    <View style={styles.nothing}>
      <Pane corner={SHAPE.round} style={styles.bubble}><Icon name={icon} color={theme.link} size={32} /></Pane>
      <Heading level="sheet" style={styles.middle}>{title}</Heading>
      <Body muted style={styles.middle}>{text}</Body>
      <View style={styles.wide}>{children}</View>
    </View>
  );
}

const SLOW_MS = 300;

// The shape of what will stand here, once it takes longer than a moment.
export function Bones({count, label}) {
  const theme = useTheme();
  const [isSlow, setIsSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setIsSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, []);
  if (!isSlow) return null;
  const bone = {backgroundColor: theme.inset};
  return (
    <View accessible accessibilityLabel={label} accessibilityLiveRegion="polite">
      {Array.from({length: count}, (_, index) => (
        <Pane key={index} style={styles.bones}>
          <View style={[styles.boneIcon, bone]} />
          <View style={styles.rowText}>
            <View style={[styles.bone, bone]} />
            <View style={[styles.bone, styles.shortBone, bone]} />
          </View>
        </Pane>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  letters: {fontFamily: FONT, includeFontPadding: false},
  screen: {paddingHorizontal: 18, paddingTop: 14, width: '100%', maxWidth: 640, alignSelf: 'center'},
  title: {fontSize: 31, lineHeight: 40, fontWeight: '700', letterSpacing: -0.7, marginBottom: 2},
  page: {fontSize: 25, lineHeight: 33, fontWeight: '700', letterSpacing: -0.5},
  card: {padding: 16},
  cardAlone: {marginTop: 12},
  sheet: {fontSize: 19, lineHeight: 27, fontWeight: '700'},
  section: {fontSize: 16, lineHeight: 24, fontWeight: '600'},
  body: {fontSize: 15, lineHeight: 23},
  small: {fontSize: 13, lineHeight: 20},
  medium: {fontWeight: '500'},
  strong: {fontWeight: '600'},
  middle: {textAlign: 'center'},
  wide: {alignSelf: 'stretch'},
  cardTitle: {marginTop: 20, marginBottom: 8, marginHorizontal: 4},
  line: {height: 1, marginLeft: 66, marginRight: 14},
  kind: {alignItems: 'center', justifyContent: 'center'},
  button: {marginTop: 12},
  buttonPane: {
    minHeight: TOUCH,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 20,
    paddingVertical: 11,
  },
  buttonText: {fontSize: 15, lineHeight: 23, fontWeight: '600', textAlign: 'center', flexShrink: 1},
  before: {marginRight: 8},
  big: {minHeight: 68, flexDirection: 'row', alignItems: 'center', paddingHorizontal: 18, paddingVertical: 12},
  bigIcon: {width: 28, alignItems: 'center', marginRight: 12},
  bigText: {fontSize: 16, lineHeight: 24, fontWeight: '600'},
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
  onWall: {marginTop: 16, paddingLeft: 18, paddingRight: 14},
  pair: {flexDirection: 'row', flexWrap: 'wrap', columnGap: 10},
  half: {flexGrow: 1, minWidth: 145, maxWidth: '100%'}, // as wide as its words, or a line of its own
  textButtonLabel: {textAlign: 'left', marginHorizontal: 4, marginLeft: 0},
  iconButton: {minWidth: TOUCH, minHeight: TOUCH, alignItems: 'center', justifyContent: 'center'},
  round: {width: 44, height: 44, alignItems: 'center', justifyContent: 'center'},
  off: {opacity: 0.55},
  field: {marginTop: 12},
  label: {fontSize: 15, lineHeight: 23, fontWeight: '600', marginBottom: 6, marginHorizontal: 4},
  inputBox: {flexDirection: 'row', alignItems: 'center', borderWidth: 2, borderRadius: RADIUS, minHeight: 52},
  input: {flex: 1, fontSize: 16, minHeight: TOUCH, paddingHorizontal: 14, paddingVertical: 8},
  tall: {minHeight: 132, textAlignVertical: 'top'},
  tabs: {flexDirection: 'row', padding: 3, borderRadius: SHAPE.tile + 3, marginTop: 10},
  tab: {flex: 1, minHeight: TOUCH, justifyContent: 'center', paddingHorizontal: 6, paddingVertical: 8},
  tabText: {fontSize: 14, lineHeight: 21, fontWeight: '600', textAlign: 'center', textAlignVertical: 'center'},
  pageHeader: {flexDirection: 'row', alignItems: 'center', minHeight: 52, marginBottom: 4},
  pageTitle: {flex: 1, marginLeft: 10},
  search: {flexDirection: 'row', alignItems: 'center', minHeight: TOUCH, paddingLeft: 16, marginTop: 12},
  searchRing: {borderWidth: 2, borderRadius: SHAPE.round},
  searchInput: {paddingHorizontal: 8},
  help: {marginTop: 4, marginHorizontal: 4},
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    minHeight: 60,
    paddingVertical: 10,
    paddingHorizontal: 14,
  },
  rowText: {flex: 1},
  rowSpinner: {width: 40, height: 40, alignItems: 'center', justifyContent: 'center'},
  block: {alignItems: 'flex-start'},
  toggle: {width: 52, height: 32, borderRadius: 16},
  knob: {position: 'absolute', top: 3, left: 3, width: 26, height: 26, borderRadius: 13, backgroundColor: '#ffffff'},
  choices: {flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginTop: 8},
  choice: {
    minHeight: TOUCH,
    minWidth: 72,
    justifyContent: 'center',
    paddingHorizontal: 18,
    paddingVertical: 10,
  },
  banner: {marginTop: 12},
  bannerPane: {flexDirection: 'row', padding: 14},
  bannerIcon: {marginRight: 10},
  numberPane: {alignSelf: 'center', minWidth: 168, minHeight: 168, paddingHorizontal: 28, justifyContent: 'center', marginVertical: 16},
  number: {fontSize: 64, lineHeight: 84, fontWeight: '700', textAlign: 'center', letterSpacing: 4},
  waiting: {flexDirection: 'row', alignItems: 'center', minHeight: TOUCH},
  waitingText: {flex: 1, marginLeft: 12},
  nothing: {alignItems: 'center', gap: 6, paddingHorizontal: 16, paddingTop: 36, paddingBottom: 12},
  bubble: {width: 76, height: 76, alignItems: 'center', justifyContent: 'center', marginBottom: 8},
  bones: {flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 68, padding: 12, marginTop: 8},
  boneIcon: {width: 40, height: 40, borderRadius: 13},
  bone: {height: 12, borderRadius: 6},
  shortBone: {width: '45%', marginTop: 8},
});
