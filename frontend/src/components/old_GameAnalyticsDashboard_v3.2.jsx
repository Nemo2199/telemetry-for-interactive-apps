//пытаемся менять логику анализа #3
//не вышло
import React, { useState, useEffect } from 'react';
import { LineChart, BarChart, XAxis, YAxis, CartesianGrid, Tooltip, Legend, Bar, Line } from 'recharts';

const GameAnalyticsDashboard = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [analysisTypes, setAnalysisTypes] = useState([]);
  const [selectedAnalysis, setSelectedAnalysis] = useState(null);

  // Changed from numeric/categorical to target/group_by fields
  const [targetFields, setTargetFields] = useState([]);
  const [groupByFields, setGroupByFields] = useState([]);

  const [selectedField, setSelectedField] = useState('');
  const [selectedGroupBy, setSelectedGroupBy] = useState('');
  const [analysisResults, setAnalysisResults] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');

  // For login
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggedIn, setIsLoggedIn] = useState(false);

  // Login function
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
        fetchAnalysisTypes(data.access_token);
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

  // Fetch games
  const fetchGames = async (currentToken) => {
    try {
      const response = await fetch('http://localhost:8000/games/', {
        headers: {
          'Authorization': `Bearer ${currentToken}`
        }
      });

      if (response.ok) {
        const data = await response.json();
        setGames(data.games);
      } else {
        // Handle error
        console.error('Failed to fetch games');
      }
    } catch (err) {
      console.error(err);
    }
  };

  // Fetch analysis types
  const fetchAnalysisTypes = async (currentToken) => {
    try {
      const response = await fetch('http://localhost:8000/analysis-types/', {
        headers: {
          'Authorization': `Bearer ${currentToken}`
        }
      });

      if (response.ok) {
        const data = await response.json();
        setAnalysisTypes(data.analysis_types);
      } else {
        // Handle error
        console.error('Failed to fetch analysis types');
      }
    } catch (err) {
      console.error(err);
    }
  };

  // Fetch fields for a game
  const fetchGameFields = async (gameName, version) => {
    try {
      const response = await fetch(`http://localhost:8000/game-fields/${gameName}/${version}`, {
        headers: {
          'Authorization': `Bearer ${token}`
        }
      });

      if (response.ok) {
        const data = await response.json();
        // Changed to use the new fields structure
        setTargetFields(data.target_fields);
        setGroupByFields(data.group_by_fields);
      } else {
        // Handle error
        console.error('Failed to fetch game fields');
      }
    } catch (err) {
      console.error(err);
    }
  };

  // Handle game selection
  const handleGameSelect = (game) => {
    setSelectedGame(game);
    fetchGameFields(game.game_name, game.version);
    setSelectedField('');
    setSelectedGroupBy('');
    setAnalysisResults(null);
  };

  // Handle analysis type selection
  const handleAnalysisSelect = (analysis) => {
    setSelectedAnalysis(analysis);
    setSelectedField('');
    setSelectedGroupBy('');
    setAnalysisResults(null);
  };

  // Run analysis
  const runAnalysis = async () => {
    if (!selectedGame || !selectedAnalysis || !selectedField || !selectedGroupBy) {
      setError('Пожалуйста, заполните все поля');
      return;
    }

    setIsLoading(true);
    setError('');

    try {
      const requestBody = {
        game_name: selectedGame.game_name,
        game_version: selectedGame.version,
        analysis_id: selectedAnalysis.id,
        target_field: selectedField,
        group_by_field: selectedGroupBy,
        filter_conditions: null
      };

      const response = await fetch('http://localhost:8000/run-analysis/', {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(requestBody)
      });

      if (response.ok) {
        const data = await response.json();
        setAnalysisResults(data.result);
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

  // Check for token in localStorage on component mount
  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      setIsLoggedIn(true);
      fetchGames(storedToken);
      fetchAnalysisTypes(storedToken);
    }
  }, []);

  // Render chart based on analysis type
  const renderChart = () => {
    if (!analysisResults || analysisResults.length === 0) {
      return null;
    }

    // Handle different analysis types properly
    if (selectedAnalysis.id === 'distribution') {
      // For distribution, we need to transform the nested structure
      const chartData = [];

      analysisResults.forEach(item => {
        const groupName = item._id || 'Неизвестно';
        // Each item.result is an array of {value, counts} objects
        if (Array.isArray(item.result)) {
          item.result.forEach(point => {
            chartData.push({
              group: groupName,
              name: point.value,
              count: point.count
            });
          });
        }
      });

      return (
        <BarChart width={600} height={300} data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="name" />
          <YAxis />
          <Tooltip />
          <Legend />
          <Bar dataKey="count" fill="#8884d8" name="Количество" />
        </BarChart>
      );
    } else {
      // For other analysis types (max, min, avg, counts)
      const chartData = analysisResults.map(item => ({
        name: String(item._id || 'Неизвестно'),
        value: typeof item.result === 'number' ? item.result : 0
      }));

      // Different colors based on analysis type
      let barColor;
      let barLabel;

      switch(selectedAnalysis.id) {
        case 'max_value':
          barColor = '#82ca9d'; // Green
          barLabel = 'Максимум';
          break;
        case 'min_value':
          barColor = '#ff8042'; // Orange
          barLabel = 'Минимум';
          break;
        case 'average_value':
          barColor = '#8884d8'; // Purple
          barLabel = 'Среднее';
          break;
        case 'count_by_group':
          barColor = '#0088FE'; // Blue
          barLabel = 'Количество';
          break;
        default:
          barColor = '#82ca9d';
          barLabel = 'Значение';
      }

      return (
        <BarChart width={600} height={300} data={chartData}>
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="name" />
          <YAxis />
          <Tooltip />
          <Legend />
          <Bar dataKey="value" fill={barColor} name={barLabel} />
        </BarChart>
      );
    }
  };

  // Render results table based on analysis type
  const renderResultsTable = () => {
    if (!analysisResults || analysisResults.length === 0) {
      return <p>Нет данных для отображения.</p>;
    }

    if (selectedAnalysis.id === 'distribution') {
      return (
        <table className="min-w-full border-collapse">
          <thead>
            <tr>
              <th className="border p-2 bg-gray-50">Группа</th>
              <th className="border p-2 bg-gray-50">Значение</th>
              <th className="border p-2 bg-gray-50">Количество</th>
            </tr>
          </thead>
          <tbody>
            {analysisResults.flatMap((item, index) =>
              Array.isArray(item.result) ? item.result.map((point, pointIndex) => (
                <tr key={`${index}-${pointIndex}`}>
                  <td className="border p-2">{item._id || 'Неизвестно'}</td>
                  <td className="border p-2">{point.value}</td>
                  <td className="border p-2">{point.count}</td>
                </tr>
              )) : []
            )}
          </tbody>
        </table>
      );
    } else {
      let valueHeader;
      switch(selectedAnalysis.id) {
        case 'max_value':
          valueHeader = 'Максимальное значение';
          break;
        case 'min_value':
          valueHeader = 'Минимальное значение';
          break;
        case 'average_value':
          valueHeader = 'Среднее значение';
          break;
        case 'count_by_group':
          valueHeader = 'Количество';
          break;
        default:
          valueHeader = 'Значение';
      }

      return (
        <table className="min-w-full border-collapse">
          <thead>
            <tr>
              <th className="border p-2 bg-gray-50">Группа</th>
              <th className="border p-2 bg-gray-50">{valueHeader}</th>
            </tr>
          </thead>
          <tbody>
            {analysisResults.map((item, index) => (
              <tr key={index}>
                <td className="border p-2">{item._id || 'Неизвестно'}</td>
                <td className="border p-2">
                  {typeof item.result === 'number'
                    ? (selectedAnalysis.id === 'average_value'
                      ? item.result.toFixed(2)
                      : item.result.toString())
                    : JSON.stringify(item.result)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      );
    }
  };

  // Login form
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

  // Main dashboard
  return (
    <div className="bg-gray-100 min-h-screen p-4">
      <div className="max-w-6xl mx-auto">
        <h1 className="text-2xl font-bold mb-6">Game Analytics Dashboard</h1>

        {/* Step 1: Select Game */}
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

        {/* Step 2: Select Analysis Type */}
        {selectedGame && (
          <div className="bg-white p-4 rounded-lg shadow-md mb-4">
            <h2 className="text-lg font-semibold mb-3">2. Выберите тип анализа</h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
              {analysisTypes.map((analysis, index) => (
                <div
                  key={index}
                  onClick={() => handleAnalysisSelect(analysis)}
                  className={`p-3 border rounded-md cursor-pointer hover:bg-gray-50 ${selectedAnalysis && selectedAnalysis.id === analysis.id ? 'bg-blue-100 border-blue-500' : ''}`}
                >
                  <div className="font-medium">{analysis.name}</div>
                  <div className="text-sm text-gray-500">{analysis.description}</div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Step 3: Select Fields */}
        {selectedAnalysis && (
          <div className="bg-white p-4 rounded-lg shadow-md mb-4">
            <h2 className="text-lg font-semibold mb-3">3. Выберите поля для анализа</h2>

            {selectedAnalysis.field_type !== 'categorical' && (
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
            )}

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
              onClick={runAnalysis}
              disabled={isLoading || (!selectedField && selectedAnalysis.field_type !== 'categorical') || !selectedGroupBy}
              className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
            >
              {isLoading ? 'Выполнение...' : 'Выполнить анализ'}
            </button>
          </div>
        )}

        {/* Results */}
        {analysisResults && (
          <div className="bg-white p-4 rounded-lg shadow-md">
            <h2 className="text-lg font-semibold mb-3">Результаты анализа</h2>

            {analysisResults.length === 0 ? (
              <div className="text-center p-4 text-gray-500">
                Нет данных, соответствующих запросу
              </div>
            ) : (
              <>
                <div className="mb-4">
                  {renderChart()}
                </div>

                <div className="overflow-x-auto">
                  {renderResultsTable()}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;