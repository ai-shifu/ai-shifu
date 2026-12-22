import {
  forwardRef,
  type ComponentPropsWithoutRef,
  useCallback,
  useEffect,
  useRef,
  useState,
} from 'react';
import { useTranslation } from 'react-i18next';
import { formatModelCreditMultiplier } from '@/lib/model-options';
import api from '@/api';
import type { ModelIndex } from '@/types/shifu';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/Select';

export type ModelIndexOption = {
  index: ModelIndex;
  display_name: string;
  available: boolean;
  is_default?: boolean;
  credit_multiplier?: number | null;
  credit_multiplier_label?: string | null;
};

type CourseModelSelectProps = Omit<
  ComponentPropsWithoutRef<typeof SelectTrigger>,
  'value' | 'onChange'
> & {
  value: ModelIndex | null;
  onChange: (index: ModelIndex) => void;
  displayName?: string;
  catalog?: {
    options: ModelIndexOption[];
    refresh: () => void;
  };
};

const CourseModelSelect = forwardRef<HTMLButtonElement, CourseModelSelectProps>(
  function CourseModelSelect(
    { value, onChange, displayName, disabled, catalog, ...triggerProps },
    ref,
  ) {
    const { t } = useTranslation();
    const [textOptions, setOptions] = useState<ModelIndexOption[]>([]);
    const requestVersion = useRef(0);
    const selectedThisOpen = useRef(false);
    const pointerType = useRef('touch');
    const loadOptions = useCallback(async () => {
      const version = ++requestVersion.current;
      try {
        const result = await api.getCourseModelOptions({});
        if (version === requestVersion.current)
          setOptions(
            Array.isArray(result)
              ? result
                  .filter(item => /^[1-9]$/.test(item.index))
                  .sort((a, b) => Number(a.index) - Number(b.index))
              : [],
          );
      } catch {
        // Retain the last known labels when a catalog refresh fails.
      }
    }, []);
    const usesExternalCatalog = catalog !== undefined;
    useEffect(() => {
      if (usesExternalCatalog) return;
      void loadOptions();
      return () => {
        requestVersion.current++;
      };
    }, [loadOptions, usesExternalCatalog]);
    const select = (index: ModelIndex) => {
      if (disabled || selectedThisOpen.current) return;
      selectedThisOpen.current = true;
      onChange(index);
    };
    const optionLabel = (option: ModelIndexOption) => {
      const multiplier = formatModelCreditMultiplier(
        option.credit_multiplier,
        option.credit_multiplier_label,
        t('module.operationsConfig.fields.multiplierSuffix'),
      );
      return (
        <span className='flex w-full items-center gap-2'>
          <span>{option.display_name}</span>
          {multiplier ? (
            <span className='text-xs text-muted-foreground'>{multiplier}</span>
          ) : null}
        </span>
      );
    };
    const options = catalog?.options ?? textOptions;
    const selected =
      options.find(item => item.index === value) ||
      (catalog && options.find(item => item.is_default));
    const selectedValue = selected?.index ?? value;
    return (
      <div className='space-y-2'>
        <Select
          value={selectedValue || ''}
          onValueChange={index => select(index as ModelIndex)}
          onOpenChange={open => {
            if (open) {
              selectedThisOpen.current = false;
              if (catalog) catalog.refresh();
              else void loadOptions();
            }
          }}
          disabled={disabled}
        >
          <SelectTrigger
            className='h-9'
            {...triggerProps}
            ref={ref}
          >
            <SelectValue asChild>
              <span>
                {selected
                  ? optionLabel(selected)
                  : displayName ||
                    t('module.shifuSetting.modelOptions.unavailable')}
                {catalog && selected && !selected.available ? (
                  <span className='ml-2 text-xs text-muted-foreground'>
                    {t('module.shifuSetting.modelOptions.unavailable')}
                  </span>
                ) : null}
              </span>
            </SelectValue>
          </SelectTrigger>
          <SelectContent>
            {options.map(option => (
              <SelectItem
                key={option.index}
                value={option.index}
                textValue={option.display_name}
                disabled={!option.available}
                // Radix does not emit onValueChange for the selected item.
                // An explicit re-selection must still persist a fallback to 1.
                onPointerDown={event => {
                  pointerType.current = event.pointerType;
                }}
                onPointerMove={event => {
                  pointerType.current = event.pointerType;
                }}
                onPointerUp={event => {
                  if (
                    !event.defaultPrevented &&
                    pointerType.current === 'mouse' &&
                    option.available &&
                    option.index === selectedValue
                  )
                    select(option.index);
                }}
                onClick={event => {
                  if (
                    !event.defaultPrevented &&
                    pointerType.current !== 'mouse' &&
                    option.available &&
                    option.index === selectedValue
                  )
                    select(option.index);
                }}
                onKeyDown={event => {
                  if (
                    option.available &&
                    option.index === selectedValue &&
                    (event.key === 'Enter' || event.key === ' ')
                  )
                    select(option.index);
                }}
              >
                {optionLabel(option)}
                {!option.available ? (
                  <span className='ml-2 text-xs text-muted-foreground'>
                    {t('module.shifuSetting.modelOptions.unavailable')}
                  </span>
                ) : null}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    );
  },
);

export default CourseModelSelect;
