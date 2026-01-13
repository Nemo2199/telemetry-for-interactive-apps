// без tailwind

import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend } from 'recharts';

const GameAnalyticsDashboard = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [targetFields, setTargetFields] = useState([]);
  const [groupByFields, setGroupByFields] = useState([]);
  const [selectedField, setSelectedField] = useState('');
  const [selectedGroupBy, setSelectedGroupBy] = useState('');
  const [analysisResults, setAnalysisResults] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggedIn, setIsLoggedIn] = useState(false);

  const handleLogin = async () => {
    setIsLoading(true);
    setError('');
    try {
      const formData = new FormData();
      formData.append('username', username);
      formData.append('password', password);
      const response = await fetch('http://localhost:8000/token-developer', {
        method: 'POST',
        body: formData
      });
      const data = await response.json();
      if (response.ok) {
        setToken(data.access_token);
        setIsLoggedIn(true);
        localStorage.setItem('token', data.access_token);
        fetchGames(data.access_token);
      } else {
        setError(data.detail || 'Ошибка авторизации');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  const fetchGames = async (currentToken) => {
    try {
      const response = await fetch('http://localhost:8000/games/', {
        headers: { 'Authorization': `Bearer ${currentToken}` }
      });
      if (response.ok) {
        const data = await response.json();
        setGames(data.games);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const fetchGameFields = async (gameName, version) => {
    try {
      const response = await fetch(`http://localhost:8000/game-fields/${gameName}/${version}`, {
        headers: { 'Authorization': `Bearer ${token}` }
      });
      if (response.ok) {
        const data = await response.json();
        setTargetFields(data.target_fields);
        setGroupByFields(data.group_by_fields);
      }
    } catch (err) {
      console.error(err);
    }
  };

  const handleGameSelect = (game) => {
    setSelectedGame(game);
    fetchGameFields(game.game_name, game.version);
    setSelectedField('');
    setSelectedGroupBy('');
    setAnalysisResults(null);
  };

  const runAllAnalyses = async () => {
    if (!selectedGame || !selectedField || !selectedGroupBy) {
      setError('Пожалуйста, заполните все поля');
      return;
    }
    setIsLoading(true);
    setError('');
    try {
      const requestBody = {
        game_name: selectedGame.game_name,
        game_version: selectedGame.version,
        target_field: selectedField,
        group_by_field: selectedGroupBy,
        filter_conditions: null
      };
      const response = await fetch('http://localhost:8000/run-all-analyses/', {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(requestBody)
      });
      if (response.ok) {
        const data = await response.json();
        setAnalysisResults(data.analyses);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Ошибка выполнения анализа');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      setIsLoggedIn(true);
      fetchGames(storedToken);
    }
  }, []);

  const renderChart = (analysisId, data) => {
    if (!data || data.length === 0) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }
    const chartData = data.map(item => ({
      name: item._id || 'Неизвестно',
      value: item.result
    }));
    return (
      <BarChart width={400} height={200} data={chartData}>
        <CartesianGrid strokeDasharray="3 3" />
        <XAxis dataKey="name" />
        <YAxis />
        <Tooltip />
        <Legend />
        <Bar dataKey="value" fill="#82ca9d" />
      </BarChart>
    );
  };

  if (!isLoggedIn) {
    return (
      <div className="flex flex-col items-center justify-center min-h-screen bg-gray-100 p-4">
        <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-md">
          <h1 className="text-2xl font-bold mb-6 text-center">Game Analytics Dashboard</h1>
          <div className="mb-4">
            <label className="block text-gray-700 mb-2">Имя пользователя</label>
            <input
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          <div className="mb-6">
            <label className="block text-gray-700 mb-2">Пароль</label>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          {error && <div className="mb-4 text-red-500">{error}</div>}
          <button
            onClick={handleLogin}
            disabled={isLoading}
            className="w-full bg-blue-500 text-white py-2 rounded-md hover:bg-blue-600"
          >
            {isLoading ? 'Вход...' : 'Войти'}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="bg-gray-100 min-h-screen p-4">
      <div className="max-w-7xl mx-auto">
        <h1 className="text-2xl font-bold mb-6">Game Analytics Dashboard</h1>

        <div className="bg-white p-4 rounded-lg shadow-md mb-4">
          <h2 className="text-lg font-semibold mb-3">1. Выберите игру</h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2">
            {games.map((game, index) => (
              <div
                key={index}
                onClick={() => handleGameSelect(game)}
                className={`p-3 border rounded-md cursor-pointer hover:bg-gray-50 ${selectedGame && selectedGame.game_name === game.game_name ? 'bg-blue-100 border-blue-500' : ''}`}
              >
                <div className="font-medium">{game.game_name}</div>
                <div className="text-sm text-gray-500">Версия: {game.version}</div>
              </div>
            ))}
          </div>
        </div>

        {selectedGame && (
          <div className="bg-white p-4 rounded-lg shadow-md mb-4">
            <h2 className="text-lg font-semibold mb-3">2. Выберите поля для анализа</h2>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">Целевое поле (данные из Results)</label>
              <select
                value={selectedField}
                onChange={(e) => setSelectedField(e.target.value)}
                className="w-full px-3 py-2 border rounded-md"
              >
                <option value="">Выберите поле</option>
                {targetFields.map((field, index) => (
                  <option key={index} value={field}>{field}</option>
                ))}
              </select>
            </div>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">Группировать по (данные из Player или Device)</label>
              <select
                value={selectedGroupBy}
                onChange={(e) => setSelectedGroupBy(e.target.value)}
                className="w-full px-3 py-2 border rounded-md"
              >
                <option value="">Выберите поле</option>
                {groupByFields.map((field, index) => (
                  <option key={index} value={field}>{field}</option>
                ))}
              </select>
            </div>
            {error && <div className="mb-4 text-red-500">{error}</div>}
            <button
              onClick={runAllAnalyses}
              disabled={isLoading || !selectedField || !selectedGroupBy}
              className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
            >
              {isLoading ? 'Выполнение...' : 'Показать все анализы'}
            </button>
          </div>
        )}

        {analysisResults && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '1.5rem', width: '100%' }}>
            {Object.entries(analysisResults).map(([analysisId, analysis], index, array) => {
              const isLastOdd = array.length % 2 === 1 && index === array.length - 1;
              return (
                <div
                  key={analysisId}
                  style={{
                    backgroundColor: 'white',
                    padding: '1rem',
                    borderRadius: '0.5rem',
                    boxShadow: '0 4px 6px rgba(0, 0, 0, 0.1)',
                    ...(isLastOdd ? { gridColumn: 'span 2', maxWidth: '32rem', margin: '0 auto' } : { width: '100%' })
                  }}
                >
                  <h2 style={{ fontSize: '1.125rem', fontWeight: '600', marginBottom: '0.75rem' }}>{analysis.name}</h2>
                  <div style={{ marginBottom: '1rem' }}>
                    {renderChart(analysisId, analysis.result)}
                  </div>
                  <div style={{ overflowX: 'auto' }}>
                    <table style={{ minWidth: '100%', borderCollapse: 'collapse' }}>
                      <thead>
                        <tr>
                          <th style={{ border: '1px solid #e5e7eb', padding: '0.5rem', backgroundColor: '#f9fafb', textAlign: 'left' }}>Группа</th>
                          <th style={{ border: '1px solid #e5e7eb', padding: '0.5rem', backgroundColor: '#f9fafb', textAlign: 'left' }}>Значение</th>
                        </tr>
                      </thead>
                      <tbody>
                        {analysis.result.map((item, index) => (
                          <tr key={index}>
                            <td style={{ border: '1px solid #e5e7eb', padding: '0.5rem' }}>{item._id || 'Неизвестно'}</td>
                            <td style={{ border: '1px solid #e5e7eb', padding: '0.5rem' }}>{item.result}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;