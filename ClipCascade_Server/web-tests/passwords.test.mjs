// Run with: node --test ClipCascade_Server/web-tests/passwords.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import {loadScripts} from './load-scripts.mjs';

/** passwords.js with a server that answers like this. Texts are their own keys. */
function page(answer) {
  const asked = [];
  class UserMessage extends Error {}
  const window = loadScripts(['passwords.js'], {
    window: {ClipCascadeI18n: {t: (key, vars) => (vars ? `${key} ${JSON.stringify(vars)}` : key), apply() {}},
      ClipCascadeUI: {UserMessage}, ClipCascadeKeys: {}},
    fetch: async address => { asked.push(address); return answer(); },
    console: {warn() {}},
  });
  return {...window.ClipCascadePasswords, asked, UserMessage};
}
const json = (body, status = 200) => () => new Response(JSON.stringify(body), {status});

test('asks how an account wants its password, with any name', async () => {
  const {parametersOf, parametersOfNewAccount, asked} = page(json({v: 1}));
  assert.deepEqual(await parametersOf('Lan & Bình=?'), {v: 1});
  assert.equal(new URL(asked[0], 'http://server.test').searchParams.get('username'), 'Lan & Bình=?');
  await parametersOfNewAccount();
  assert.equal(asked[1], '/sign-in-parameters/new-account');
});

test('only a real answer counts, so nothing weaker is ever sent because of an error', async () => {
  const answers = {
    'form.askedTooOften': [json({reason: 'wait', minutes: 1}, 429)],
    'form.failed': [json({v: 1}, 502), json({v: 3}), json({}), json(null), () => new Response('<!DOCTYPE html>'), () => { throw new TypeError('offline'); }],
  };
  for (const [message, list] of Object.entries(answers)) {
    for (const answer of list) {
      const {parametersOf, UserMessage} = page(answer);
      await assert.rejects(parametersOf('lan'), error => error instanceof UserMessage && error.message === message);
    }
  }
});

test('a new account with a key of its own says which apps it needs', () => {
  const {showNewAccountNote} = page(json({}));
  const node = {};
  showNewAccountNote(node, {v: 2});
  assert.deepEqual(node, {hidden: false, textContent: 'form.needsVersion {"version":"3.13.0"}'});
  showNewAccountNote(node, {v: 1});
  assert.deepEqual(node, {hidden: true, textContent: ''});
});
