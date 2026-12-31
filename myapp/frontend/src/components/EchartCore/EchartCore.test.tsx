import React from 'react';
import { render } from '@testing-library/react';
import * as echarts from 'echarts';
import EchartCore from './EchartCore';

jest.mock('echarts', () => ({ init: jest.fn() }));

// 回归：EchartCore 曾每次 option 变化都 echarts.init 同一 DOM 且不 dispose，
// 控制台报「There is a chart instance already initialized on the dom」并泄漏实例。
test('option 变化复用同一图表实例，卸载时释放', () => {
  const setOption = jest.fn();
  const dispose = jest.fn();
  (echarts.init as jest.Mock).mockImplementation(() => ({ setOption, dispose }));

  const { rerender, unmount } = render(<EchartCore option={{ series: [] }} />);
  expect(echarts.init).toHaveBeenCalledTimes(1);

  rerender(<EchartCore option={{ series: [{ type: 'bar', data: [1] }] }} />);
  expect(echarts.init).toHaveBeenCalledTimes(1);
  expect(setOption).toHaveBeenCalledTimes(2);

  unmount();
  expect(dispose).toHaveBeenCalledTimes(1);
});
