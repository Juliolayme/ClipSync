// The setting for content that may be sensitive, docs/v1/GROUP5.md. `sensitive` is {mode, set}.
import {Body, Card, Choices, Small} from './ui';
import {SENSITIVE_MODES} from '../DevicePreferences';
import {useT} from '../I18n';

export default function SensitiveSettings({sensitive}) {
  const t = useT();
  return (
    <Card title={t('sensitive.title')}>
      <Body muted>{t('sensitive.text')}</Body>
      <Choices
        label={t('sensitive.title')}
        value={sensitive.mode}
        onChange={sensitive.set}
        options={SENSITIVE_MODES.map(mode => ({value: mode, label: t(`sensitive.mode.${mode}`)}))}
      />
      <Small style={{marginTop: 8}}>{t('sensitive.limits')}</Small>
    </Card>
  );
}
