import type React from 'react';
import { useEffect, useMemo, useState } from 'react';
import { DefinitionTooltip, Dropdown, NumberInput, TextInput } from '@carbon/react';
import { ProviderFieldsForm } from '../shared';
import { useAppSelector } from '@/hooks';
import { selectOperatorMetadata } from '@/selectors';
import type { ElyraAppData, ElyraController, OperatorFeature } from '@/types';
import common from '../../CommonPropertiesPanel.module.scss';

interface OperatorSettingsPanelBodyProps {
  controller: ElyraController;
}

const PROVIDER_SELECTOR_BY_CONFIG: Record<string, string> = {
  provider_config: 'provider',
  embedding_provider_config: 'embedding_provider',
};

export function OperatorSettingsPanelBody({ controller }: OperatorSettingsPanelBodyProps): React.JSX.Element {
  const operatorMetadata = useAppSelector(selectOperatorMetadata);
  const { nodeId, pipelineFlow } = controller.getAppData() as ElyraAppData;
  const operator = pipelineFlow?.pipelines?.[0]?.nodes?.find((node) => node.id === nodeId)?.op ?? '';
  const attributes = useMemo(
    (): Record<string, OperatorFeature> => operatorMetadata[operator]?.attributes ?? {},
    [operator, operatorMetadata]
  );
  const initialValues = useMemo(() => {
    const values: Record<string, unknown> = {};
    for (const [key, attribute] of Object.entries(attributes)) {
      values[key] = controller.getPropertyValue({ name: key }) ?? attribute.default;
    }
    return values;
  }, [attributes, controller]);
  const [values, setValues] = useState(initialValues);

  useEffect(() => {
    setValues(initialValues);
  }, [initialValues]);

  function update(key: string, value: unknown): void {
    controller.updatePropertyValue({ name: key }, value);
    setValues((current) => ({ ...current, [key]: value }));
  }

  function updateProviderConfig(key: string, field: string, value: unknown): void {
    const current = values[key];
    const config = current && typeof current === 'object' && !Array.isArray(current)
      ? (current as Record<string, unknown>)
      : {};
    update(key, { ...config, [field]: value });
  }

  return (
    <div className={common.commonPropertiesPanelBody}>
      {Object.entries(attributes).map(([key, attribute]) => {
        const value = values[key];
        if (attribute.providers) {
          const selectorKey = PROVIDER_SELECTOR_BY_CONFIG[key] ?? 'provider';
          const selectorAttribute = attributes[selectorKey];
          const selectedProvider = String(values[selectorKey] ?? selectorAttribute?.default ?? '');
          const providerSchema = attribute.providers[selectedProvider];
          const config = value && typeof value === 'object' && !Array.isArray(value)
            ? (value as Record<string, unknown>)
            : {};
          if (!providerSchema?.properties) {
            return null;
          }
          return (
            <section className={common.subSection} key={key}>
              <h4>{attribute.name ?? key}</h4>
              <ProviderFieldsForm
                properties={providerSchema.properties}
                values={config}
                onChange={(field, nextValue) => { updateProviderConfig(key, field, nextValue); }}
              />
            </section>
          );
        }

        const label = attribute.name ?? key;
        const labelWithHelp = (
          <div className={common.labelWithTooltip}>
            <DefinitionTooltip definition={attribute.description ?? ''} openOnHover align="right">
              {label}
            </DefinitionTooltip>
          </div>
        );
        const choices = attribute.valid_values ?? [];

        return (
          <div className={common.formField} key={key}>
            {labelWithHelp}
            {choices.length > 0 ? (
              <Dropdown
                id={`${operator}-${key}`}
                titleText={label}
                hideLabel
                label={`Select ${label.toLowerCase()}`}
                items={choices}
                selectedItem={String(value ?? '')}
                itemToString={(item: string | null) => item ?? ''}
                onChange={({ selectedItem }: { selectedItem: string | null }) => {
                  if (selectedItem && selectedItem !== value) {
                    update(key, selectedItem);
                    for (const [configKey, selectorKey] of Object.entries(PROVIDER_SELECTOR_BY_CONFIG)) {
                      if (selectorKey === key) {
                        update(configKey, {});
                      }
                    }
                  }
                }}
              />
            ) : attribute.type === 'int64' || attribute.type === 'sfloat' || attribute.type === 'double' ? (
              <NumberInput
                id={`${operator}-${key}`}
                label={label}
                hideLabel
                value={typeof value === 'number' ? value : ''}
                min={attribute.min_value}
                max={attribute.max_value}
                onChange={(_event: unknown, { value: nextValue }: { value: number | string }) => {
                  update(key, nextValue === '' ? undefined : Number(nextValue));
                }}
              />
            ) : (
              <TextInput
                id={`${operator}-${key}`}
                labelText={label}
                hideLabel
                value={typeof value === 'string' ? value : ''}
                onChange={(event: React.ChangeEvent<HTMLInputElement>) => {
                  update(key, event.target.value);
                }}
              />
            )}
          </div>
        );
      })}
    </div>
  );
}
