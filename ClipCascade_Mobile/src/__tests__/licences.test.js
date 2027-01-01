// The page with the licences, in the real app on the stand-in phone.
import {Linking, NativeModules} from 'react-native';
import React from 'react';
import ReactTestRenderer from 'react-test-renderer';
import LicencesScreen, {pieces} from '../screens/LicencesScreen';
import {STRINGS} from '../Strings';

const {act} = ReactTestRenderer;
const en = STRINGS.en;
const LINE = '='.repeat(78);
const SOURCE = `https://github.com/Juliolayme/ClipSync/tree/${'ab'.repeat(20)}`;
const LONG = Array.from({length: 4000}, (_, number) => (number % 9 ? `Line ${number}` : '')).join('\n').trim();
const TEXT = `ClipCascade 3.15.0\n    ${SOURCE}\n\n${LINE}\nWhat is inside\n${LINE}\n\nreact 19 | MIT\n\n${LINE}\nFor: react,\nscheduler\n${LINE}\n\n${LONG}\n`;
let app;

const texts = () => app.root.findAll(node => typeof node.type === 'string')
  .flatMap(node => node.children.filter(child => typeof child === 'string'));
const open = async (props = {}) => {
  await act(async () => { app = ReactTestRenderer.create(<LicencesScreen onBack={() => {}} notify={() => {}} {...props} />); });
};
const press = async label => {
  await act(async () => {
    app.root.findAll(node => typeof node.type !== 'string' && typeof node.props.onPress === 'function'
      && (node.props.label ?? node.props.accessibilityLabel) === label, {deep: false})[0].props.onPress();
  });
};
afterEach(async () => { await act(async () => app?.unmount()); app = null; });

test('nothing of the text gets lost in the pieces, and none is long', () => {
  const found = pieces(TEXT);
  expect(found.filter(piece => piece.title).map(piece => piece.title)).toEqual(['What is inside', 'For: react, scheduler']);
  const words = text => text.replace(/=+|\s+/g, ' ').trim().split(/\s+/);
  expect(words(found.map(piece => piece.title ?? piece.text).join('\n'))).toEqual(words(TEXT));
  for (const {text = ''} of found) expect(text.split('\n').length).toBeLessThanOrEqual(24);
});

test('the page opens with a little of a long text, and leads to the source of this very version', async () => {
  NativeModules.AppTools.readLicences.mockResolvedValueOnce(TEXT);
  const browser = jest.spyOn(Linking, 'openURL').mockResolvedValue();
  await open();
  const shown = texts();
  expect(shown).toContain(en['licences.intro']);
  expect(shown).toContain('What is inside');
  expect(shown.join('\n')).not.toContain('Line 3998');
  expect(shown.length).toBeLessThan(40);
  await press(en['licences.source']);
  expect(browser).toHaveBeenCalledWith(SOURCE);
});

test('without the text it says so, and still leads to the source', async () => {
  NativeModules.AppTools.readLicences.mockRejectedValueOnce(new Error('no file'));
  const browser = jest.spyOn(Linking, 'openURL').mockResolvedValue();
  await open();
  expect(texts()).toContain(en['licences.missing']);
  await press(en['licences.source']);
  expect(browser).toHaveBeenCalledWith('https://github.com/Juliolayme/ClipSync');
});
