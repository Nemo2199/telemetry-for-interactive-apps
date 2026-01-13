import React from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import GameAnalyticsDashboard from './components/GameAnalyticsDashboard';
import GameRegistration from './components/GameRegistration';
import './index.css';

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<GameAnalyticsDashboard />} />
        <Route path="/register-game" element={<GameRegistration />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App;