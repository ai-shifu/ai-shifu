import { useId } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';
import type { CourseDictationSettings } from '@/types/shifu';

export default function DictationModelSelect({
  settings,
  disabled,
  onChange,
}: {
  settings: CourseDictationSettings;
  disabled?: boolean;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const id = useId();
  const {
    dictation_model: selected = '',
    dictation_models: models = [],
    default_dictation_model: siteDefault,
  } = settings;
  if (!models.length && !selected) return null;

  const modelName = (model: string) => {
    if (model === 'openai/gpt-transcribe')
      return t('module.shifuSetting.dictationOpenAI');
    if (model === 'dashscope/qwen-audio-3.1-asr-flash')
      return t('module.shifuSetting.dictationQwen');
    return model;
  };
  const unavailable = t('module.shifuSetting.modelOptions.unavailable');
  return (
    <div className='mb-6 space-y-2'>
      <label
        htmlFor={id}
        className='text-sm font-medium text-foreground'
      >
        {t('module.shifuSetting.dictationModel')}
      </label>
      <p
        id={id + '-hint'}
        className='text-xs text-muted-foreground'
      >
        {t('module.shifuSetting.dictationDescription')}
      </p>
      <Select
        value={selected || 'default'}
        onValueChange={model => onChange(model === 'default' ? '' : model)}
        disabled={disabled}
      >
        <SelectTrigger
          id={id}
          aria-describedby={id + '-hint'}
          className='h-9'
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value='default'>
            {t('module.shifuSetting.dictationDefault', {
              model: siteDefault ? modelName(siteDefault) : unavailable,
            })}
          </SelectItem>
          {selected && !models.includes(selected) && (
            <SelectItem
              value={selected}
              disabled
            >
              {modelName(selected)}{' '}
              <span className='text-muted-foreground'>{unavailable}</span>
            </SelectItem>
          )}
          {models.map(model => (
            <SelectItem
              key={model}
              value={model}
            >
              {modelName(model)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
