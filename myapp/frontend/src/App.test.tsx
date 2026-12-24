import React from 'react';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import App from './App';

// App 依赖 Router 上下文（useNavigate/useLocation），用 MemoryRouter 包裹做冒烟渲染
test('renders app shell with logo', () => {
  render(
    <MemoryRouter initialEntries={['/frontend/']}>
      <App />
    </MemoryRouter>
  );
  const logos = screen.getAllByAltText('img');
  expect(logos.length).toBeGreaterThan(0);
});
