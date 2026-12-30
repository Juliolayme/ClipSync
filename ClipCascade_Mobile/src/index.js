/**
 * ClipCascade - A seamless clipboard syncing utility
 * Repository: https://github.com/Sathvik-Rao/ClipCascade
 *
 * Author: Sathvik Rao Poladi
 * License: GPL-3.0
 *
 * This file is the entry point for the React Native application.
 *
 */

import {AppRegistry} from 'react-native';
import App from './App';
import notifee from '@notifee/react-native';
import {handleDownloadNotification} from './DownloadNotifications';
import {handlePauseNotification} from './Pause';
import {name as appName} from './app.json';

const handleNotification = async event => {
  await handlePauseNotification(event).catch(error => console.warn('Could not end the pause', error));
  await handleDownloadNotification(event);
};
notifee.onBackgroundEvent(handleNotification);
notifee.onForegroundEvent(handleNotification);

AppRegistry.registerComponent(appName, () => App);
AppRegistry.registerHeadlessTask('Restart', () => require('./HeadlessTask'));
