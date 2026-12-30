const { createProxyMiddleware } = require('http-proxy-middleware');
const express = require('express');
const path = require('path');

// https://create-react-app.dev/docs/proxying-api-requests-in-development/
module.exports = function (app) {
    // 智能对话前端是预构建的静态资产（distChat），dev server 没有它，直接从构建产物目录提供。
    app.use('/frontend/distChat', express.static(path.resolve(__dirname, '../../static/appbuilder/frontend/distChat')));

    // 重定向 /frontend 到 /frontend/
    app.use((req, res, next) => {
        if (req.path === '/frontend' && !req.path.endsWith('/')) {
            return res.redirect(301, '/frontend/');
        }
        next();
    });

    app.use(
        ['/workflow_modelview'],
        createProxyMiddleware({
            target: process.env.PROXY_TARGET || 'http://localhost',
            changeOrigin: true,
        })
    );

    app.use(
        ['**/api/**', '/myapp', '/login', '/logout', '/idex', '/users', '/roles','/static/assets','/static/appbuilder', '/pipeline_modelview', '/project_modelview'],  //本地调试pipeline和首页的时候，不要添加/static/appbuilder代理
        createProxyMiddleware({
            target: process.env.PROXY_TARGET || 'http://localhost',
            changeOrigin: true,
        })
    );
};