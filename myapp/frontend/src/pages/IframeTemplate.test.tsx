import React from 'react';
import { render, screen } from '@testing-library/react';
import { getIframeStatus } from '../api/kubeflowApi';
import IframeTemplate from './IframeTemplate';

jest.mock('../api/kubeflowApi', () => ({ getIframeStatus: jest.fn() }));

const mockedGetIframeStatus = getIframeStatus as jest.Mock;

const baseProps: any = {
    icon: '',
    name: 'label_platform',
    title: '标注平台',
    menu_type: 'iframe',
    url: '/labelstudio/',
    children: [],
};

// 回归（BUG-015）：标注平台未接入/不可达时曾渲染空白 iframe 并报 Router 匹配错误，
// 入口不可用必须给出可读原因。
describe('IframeTemplate 接入状态', () => {
    beforeEach(() => {
        mockedGetIframeStatus.mockReset();
    });

    it('未接入时显示可读原因与入口地址，不渲染 iframe', async () => {
        mockedGetIframeStatus.mockResolvedValue({
            data: {
                available: false,
                entry_url: '/labelstudio/',
                reason: '标注平台未接入当前环境（未配置入口 LABEL_STUDIO_URL）',
            },
        });
        const { container } = render(<IframeTemplate {...baseProps} check_api="/myapp/label_platform/status" />);
        expect(await screen.findByText(/未接入当前环境/)).toBeInTheDocument();
        expect(screen.getByText(/入口地址：\/labelstudio\//)).toBeInTheDocument();
        expect(container.querySelector('iframe')).toBeNull();
        expect(mockedGetIframeStatus).toHaveBeenCalledWith('/myapp/label_platform/status');
    });

    it('可用时渲染 iframe', async () => {
        mockedGetIframeStatus.mockResolvedValue({ data: { available: true, entry_url: '/labelstudio/', reason: '' } });
        const { container } = render(<IframeTemplate {...baseProps} check_api="/myapp/label_platform/status" />);
        const iframe = await screen.findByTitle('标注平台');
        expect(iframe.getAttribute('src')).toBe('/labelstudio/');
        expect(container.querySelectorAll('iframe').length).toBe(1);
    });

    it('状态接口失败时如实提示错误，不渲染 iframe', async () => {
        mockedGetIframeStatus.mockRejectedValue(new Error('Network Error'));
        const { container } = render(<IframeTemplate {...baseProps} check_api="/myapp/label_platform/status" />);
        expect(await screen.findByText(/接入状态获取失败：Network Error/)).toBeInTheDocument();
        expect(container.querySelector('iframe')).toBeNull();
    });

    it('可用时按接入状态返回的入口地址渲染 iframe（dev 指向宿主 LS 实例）', async () => {
        mockedGetIframeStatus.mockResolvedValue({ data: { available: true, entry_url: 'http://localhost:8090/', reason: '' } });
        const { container } = render(<IframeTemplate {...baseProps} check_api="/myapp/label_platform/status" />);
        const iframe = await screen.findByTitle('标注平台');
        expect(iframe.getAttribute('src')).toBe('http://localhost:8090/');
        expect(container.querySelectorAll('iframe').length).toBe(1);
    });

    it('无 check_api 的 iframe 菜单直接渲染 iframe', () => {
        const { container } = render(<IframeTemplate {...baseProps} url="/frontend/distChat/" />);
        expect(container.querySelector('iframe')?.getAttribute('src')).toBe('/frontend/distChat/');
        expect(mockedGetIframeStatus).not.toHaveBeenCalled();
    });
});
