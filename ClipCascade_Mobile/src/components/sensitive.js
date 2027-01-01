// The setting for content that may be sensitive, docs/v1/GROUP5.md. `sensitive` is {mode, set}.
import {Choices, Group, RowBlock, Small} from './ui';
import {SENSITIVE_MODES} from '../DevicePreferences';
import {useT} from '../I18n';

export default function SensitiveSettings({sensitive}) {
  const t = useT();
  return (
    <Group title={t('sensitive.title')}>
      <RowBlock icon="hide" help={t('sensitive.text')}>
        <Choices
          label={t('sensitive.title')}
          value={sensitive.mode}
          onChange={sensitive.set}
          options={SENSITIVE_MODES.map(mode => ({value: mode, label: t(`sensitive.mode.${mode}`)}))}
        />
        <Small style={{marginTop: 8}}>{t('sensitive.limits')}</Small>
      </RowBlock>
    </Group>
  );
}
