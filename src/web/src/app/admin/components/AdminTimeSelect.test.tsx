import { useState } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import english from '@i18n/en-US/common/core.json';
import arabic from '@i18n/ar-SA/common/core.json';
import AdminTimeSelect, { parseAdminTimeValue } from './AdminTimeSelect';

jest.unmock('i18next');

const i18n = createInstance();

beforeAll(async () => {
  await i18n.init({
    lng: 'en-US',
    resources: {
      'en-US': { translation: { common: { core: english } } },
      'ar-SA': { translation: { common: { core: arabic } } },
    },
  });
});

const ControlledTimeSelect = ({
  initialValue,
  onChange,
  minTime,
  maxTime,
}: {
  initialValue: string;
  onChange: (value: string) => void;
  minTime?: string;
  maxTime?: string;
}) => {
  const [value, setValue] = useState(initialValue);
  return (
    <I18nextProvider i18n={i18n}>
      <AdminTimeSelect
        value={value}
        minTime={minTime}
        maxTime={maxTime}
        onChange={nextValue => {
          setValue(nextValue);
          onChange(nextValue);
        }}
      />
    </I18nextProvider>
  );
};

describe('AdminTimeSelect', () => {
  test('normalizes invalid time values to midnight', () => {
    expect(parseAdminTimeValue('08:30')).toEqual({
      hour: '08',
      minute: '30',
    });
    expect(parseAdminTimeValue('27:90')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('2023-10-27')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('2023-10-27Z')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('2023-10-27T00:00:00Z')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('08:30:15')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('08:30+08:00')).toEqual({
      hour: '00',
      minute: '00',
    });
    expect(parseAdminTimeValue('invalid-time')).toEqual({
      hour: '00',
      minute: '00',
    });
  });

  test('selects hour and minute with HH:mm output', () => {
    const handleChange = jest.fn();
    render(
      <ControlledTimeSelect
        initialValue='08:15'
        onChange={handleChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '08:15' }));
    fireEvent.click(
      within(screen.getByRole('group', { name: 'Hour' })).getByRole('button', {
        name: '10',
      }),
    );
    expect(handleChange).toHaveBeenLastCalledWith('10:15');

    fireEvent.click(
      within(screen.getByRole('group', { name: 'Minute' })).getByRole(
        'button',
        { name: '45' },
      ),
    );

    expect(handleChange).toHaveBeenLastCalledWith('10:45');
  });

  test('updates the open hour and minute groups when the interface language changes', async () => {
    const onChange = jest.fn();
    render(
      <ControlledTimeSelect
        initialValue='08:15'
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '08:15' }));
    expect(screen.getByRole('group', { name: 'Hour' })).toBeInTheDocument();

    try {
      await act(async () => {
        await i18n.changeLanguage('ar-SA');
      });
      fireEvent.click(
        within(screen.getByRole('group', { name: 'الساعة' })).getByRole(
          'button',
          { name: '10' },
        ),
      );
      fireEvent.click(
        within(screen.getByRole('group', { name: 'الدقيقة' })).getByRole(
          'button',
          { name: '45' },
        ),
      );
      expect(onChange).toHaveBeenLastCalledWith('10:45');
    } finally {
      await act(async () => {
        await i18n.changeLanguage('en-US');
      });
    }
  });

  test('disables options outside the min and max time range', () => {
    const handleChange = jest.fn();
    render(
      <ControlledTimeSelect
        initialValue='10:45'
        minTime='10:30'
        maxTime='11:15'
        onChange={handleChange}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: '10:45' }));

    const hourGroup = screen.getByRole('group', { name: 'Hour' });
    const minuteGroup = screen.getByRole('group', { name: 'Minute' });

    expect(
      within(hourGroup).getByRole('button', { name: '09' }),
    ).toBeDisabled();
    expect(
      within(hourGroup).getByRole('button', { name: '12' }),
    ).toBeDisabled();
    expect(
      within(minuteGroup).getByRole('button', { name: '15' }),
    ).toBeDisabled();
    expect(
      within(minuteGroup).getByRole('button', { name: '30' }),
    ).not.toBeDisabled();

    fireEvent.click(within(hourGroup).getByRole('button', { name: '11' }));

    expect(handleChange).toHaveBeenLastCalledWith('11:00');
  });
});
