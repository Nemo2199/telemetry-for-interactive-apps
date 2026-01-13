import React, { useState, useEffect } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, LineChart, Line } from 'recharts';
import { useNavigate } from 'react-router-dom';

const GameAnalyticsDashboard = () => {
  const [token, setToken] = useState('');
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [versions, setVersions] = useState([]);
  const [selectedVersion, setSelectedVersion] = useState('');
  const [targetFields, setTargetFields] = useState([]);
  const [groupByFields, setGroupByFields] = useState([]);
  const [selectedField, setSelectedField] = useState('');
  const [selectedGroupBy, setSelectedGroupBy] = useState('');
  const [analysisType, setAnalysisType] = useState('general');
  const [userId, setUserId] = useState('');
  const [analysisResults, setAnalysisResults] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [mode, setMode] = useState('analysis');
  const [gameSearch, setGameSearch] = useState('');
  const navigate = useNavigate();

  const formatNumber = (value) => {
    if (value == null || isNaN(value)) return 'Н/Д';
    if (Number.isInteger(value)) return value.toString();
    return Number(value).toFixed(3);
  };

  const handleLogin = async () => {
    setIsLoading(true);
    setError('');
    try {
      const formData = new FormData();
      formData.append('username', username);
      formData.append('password', password);
      const response = await fetch('http://localhost:8000/token-developer', {
        method: 'POST',
        body: formData,
      });
      const data = await response.json();
      if (response.ok) {
        setToken(data.access_token);
        setIsLoggedIn(true);
        localStorage.setItem('token', data.access_token);
        await fetchGames(data.access_token);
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
        headers: { Authorization: `Bearer ${currentToken}` },
      });
      if (response.ok) {
        const data = await response.json();
        setGames(data.games.map(game => ({ game_name: game.game_name })));
      } else {
        setError('Не удалось загрузить список игр');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const fetchVersions = async (gameName) => {
    try {
      const response = await fetch(`http://localhost:8000/game-versions/${gameName}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.ok) {
        const data = await response.json();
        setVersions(data.versions);
      } else {
        setError((await response.json()).detail || `Ошибка загрузки версий для ${gameName}`);
        setVersions([]);
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
      setVersions([]);
    }
  };

  const fetchGameFields = async (gameName, version) => {
    if (!gameName || !version) return;
    try {
      const response = await fetch(`http://localhost:8000/game-fields/${gameName}/${version}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (response.ok) {
        const data = await response.json();
        const filteredFields = data.target_fields.filter(
          (field) => !field.toLowerCase().includes('time') && !field.toLowerCase().includes('date')
        );
        setTargetFields(
          data.has_session_duration && !filteredFields.includes('SessionDuration')
            ? [...filteredFields, 'SessionDuration']
            : filteredFields
        );
        setGroupByFields(data.group_by_fields);
      } else {
        setError((await response.json()).detail || `Ошибка загрузки полей для ${gameName} v${version}`);
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const handleGameSelect = (game) => {
    setSelectedGame(game);
    setSelectedVersion('');
    setVersions([]);
    setTargetFields([]);
    setGroupByFields([]);
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setAnalysisResults(null);
    setError('');
    setGameSearch('');
    if (game) {
      fetchVersions(game.game_name);
    }
  };

  const handleVersionSelect = (version) => {
    setSelectedVersion(version);
    if (selectedGame && version) {
      fetchGameFields(selectedGame.game_name, version);
    }
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setAnalysisResults(null);
    setError('');
  };

  const handleAnalysisTypeChange = (type) => {
    setAnalysisType(type);
    setAnalysisResults(null);
    setSelectedField('');
    setSelectedGroupBy('');
    setUserId('');
    setError('');
  };

  const runAnalyses = async () => {
    if (!selectedGame || !selectedVersion) {
      setError('Выберите игру и версию');
      return;
    }
    if (analysisType === 'general' && (!selectedField || !selectedGroupBy)) {
      setError('Выберите целевое поле и поле группировки для общего анализа');
      return;
    }
    if (analysisType === 'user' && (!userId || isNaN(parseInt(userId)))) {
      setError('Введите корректный UserID');
      return;
    }

    setIsLoading(true);
    setError('');
    try {
      const url = analysisType === 'general'
        ? 'http://localhost:8000/run-all-analyses/'
        : 'http://localhost:8000/run-user-analysis/';
      const requestBody = analysisType === 'general'
        ? {
            game_name: selectedGame.game_name,
            game_version: selectedVersion,
            target_field: selectedField,
            group_by_field: selectedGroupBy,
            filter_conditions: null,
          }
        : {
            game_name: selectedGame.game_name,
            game_version: selectedVersion,
            user_id: parseInt(userId),
          };

      const response = await fetch(url, {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(requestBody),
      });

      if (response.ok) {
        setAnalysisResults(await response.json());
      } else {
        setError((await response.json()).detail || 'Ошибка выполнения анализа');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  const handleModeChange = (newMode) => {
    setMode(newMode);
    if (newMode === 'registration') {
      navigate('/register-game');
    }
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    if (storedToken) {
      setToken(storedToken);
      setIsLoggedIn(true);
      fetchGames(storedToken);
    } else {
      setIsLoggedIn(false);
    }
  }, []);

  const filteredGames = games.filter((game) =>
    game.game_name.toLowerCase().includes(gameSearch.toLowerCase())
  );

  const renderGeneralChart = (analysisId, data) => {
    if (!data || data.length === 0 || data.every((item) => !item.result)) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }
    const chartData = data.map((item) => ({
      name: item._id || 'Неизвестно',
      value: typeof item.result === 'number' && !isNaN(item.result) ? Number(item.result) : 0,
    }));
    return (
      <div className="chart-container">
        <BarChart
          width={400}
          height={250}
          data={chartData}
          margin={{ top: 20, right: 20, left: 0, bottom: 5 }}
          style={{ width: '100%', maxWidth: '400px' }}
        >
          <CartesianGrid strokeDasharray="3 3" />
          <XAxis dataKey="name" />
          <YAxis />
          <Tooltip formatter={(value) => (typeof value === 'number' ? formatNumber(value) : 'Н/Д')} />
          <Legend />
          <Bar dataKey="value" fill="#1a73e8" />
        </BarChart>
        <div className="overflow-x-auto mt-4">
          <table className="min-w-full border-collapse">
            <thead>
              <tr>
                <th className="border p-2 bg-gray-50 text-center">Группа</th>
                <th className="border p-2 bg-gray-50 text-center">Значение</th>
              </tr>
            </thead>
            <tbody>
              {data.map((item, idx) => (
                <tr key={idx}>
                  <td className="border p-2">{item._id || 'Неизвестно'}</td>
                  <td className="border p-2">{formatNumber(item.result)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  const renderUserCharts = (sessions, timeAnalysis) => {
    if (timeAnalysis.status === 'no_timing') {
      return <p className="text-gray-500">{timeAnalysis.message}</p>;
    }
    if (!sessions || Object.keys(sessions).length === 0) {
      return <p className="text-gray-500">Нет данных для отображения</p>;
    }

    const sessionData = Object.entries(sessions)
      .filter(([_, session]) => session.start_time)
      .map(([sessionId, session]) => ({
        sessionId,
        start_time: session.start_time,
        duration: session.duration_minutes || null,
        ...session.targets,
      }));

    if (sessionData.length === 0) {
      return <p className="text-gray-500">Нет сессий с временными метками</p>;
    }

    const targetFields = Object.keys(sessionData[0]).filter(
      (key) => key !== 'sessionId' && key !== 'start_time' && key !== 'duration'
    );

    return (
      <div>
        {timeAnalysis.message && <p className="mb-4 text-gray-700">{timeAnalysis.message}</p>}
        {sessionData.some((data) => data.duration != null) && (
          <div className="mb-8 chart-container">
            <h3 className="text-md font-semibold mb-2">Длительность сессий (минуты)</h3>
            <LineChart
              width={500}
              height={300}
              data={sessionData.filter((data) => data.duration != null)}
              margin={{ top: 20, right: 20, left: 0, bottom: 5 }}
              style={{ width: '100%', maxWidth: '500px' }}
            >
              <CartesianGrid strokeDasharray="3 3" />
              <XAxis dataKey="start_time" />
              <YAxis />
              <Tooltip formatter={(value) => (typeof value === 'number' ? formatNumber(value) : 'Н/Д')} />
              <Legend />
              <Line type="monotone" dataKey="duration" stroke="#1a73e8" />
            </LineChart>
          </div>
        )}
        {targetFields.length > 0 ? (
          targetFields.map((field) => (
            <div key={field} className="mb-8 chart-container">
              <h3 className="text-md font-semibold mb-2">{field}</h3>
              <LineChart
                width={500}
                height={300}
                data={sessionData}
                margin={{ top: 20, right: 20, left: 0, bottom: 5 }}
                style={{ width: '100%', maxWidth: '500px' }}
              >
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="start_time" />
                <YAxis />
                <Tooltip formatter={(value) => (typeof value === 'number' ? formatNumber(value) : 'Н/Д')} />
                <Legend />
                {
                  sessionData.some((data) => typeof data[field] === 'number')
                    ? <Line type="monotone" dataKey={field} stroke="#1a73e8" />
                    : <text x={50} y={50} fill="#888">Данные для {field} не числовые</text>
                }
              </LineChart>
            </div>
          ))
        ) : (
          <p className="text-gray-500">Нет целевых полей для отображения</p>
        )}
      </div>
    );
  };

  if (!isLoggedIn) {
    return (
      <div className="flex justify-center items-center min-h-screen p-4">
        <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-md">
          <h1 className="text-2xl font-bold mb-6 text-center">Game Analytics Dashboard</h1>
          <div className="mb-4">
            <label className="block text-gray-700 mb-2" htmlFor="username">Имя пользователя</label>
            <input
              id="username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          <div className="mb-6">
            <label className="block text-gray-700 mb-2" htmlFor="password">Пароль</label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          {error && <div className="mb-4 text-error">{error}</div>}
          <button
            onClick={handleLogin}
            disabled={isLoading}
            className="w-full bg-blue-500 text-white py-2 rounded-md hover:bg-blue-600 disabled:bg-gray-400"
          >
            {isLoading ? 'Вход...' : 'Войти'}
          </button>
        </div>
      </div>
    );
  }

  // Центрированная панель, если игра и версия не выбраны
  if (mode === 'analysis' && (!selectedGame || !selectedVersion)) {
    return (
      <div className="flex justify-center items-center min-h-screen bg-gray-100">
        <div className="w-80 bg-white border border-gray-200 p-4 rounded-lg shadow-md transition-all duration-300">
          <h1 className="text-xl font-bold mb-6">Game Analytics</h1>
          <div className="mb-4">
            <label className="block text-gray-700 mb-2">Режим</label>
            <div className="flex flex-col">
              <button
                className={`py-2 px-4 text-left rounded-md ${mode === 'analysis' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700'} hover:bg-blue-100`}
                onClick={() => handleModeChange('analysis')}
              >
                Анализ
              </button>
              <button
                className={`py-2 px-4 text-left rounded-md ${mode === 'registration' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700'} hover:bg-blue-100`}
                onClick={() => handleModeChange('registration')}
              >
                Регистрация игры
              </button>
            </div>
          </div>
          {mode === 'analysis' && (
            <>
              <div className="mb-4">
                <label className="block text-gray-700 mb-2">Игра</label>
                <input
                  type="text"
                  placeholder="Поиск игры..."
                  value={gameSearch}
                  onChange={(e) => setGameSearch(e.target.value)}
                  className="w-full px-3 py-2 border rounded-md"
                />
                <div className="mt-2 max-h-40 overflow-y-auto">
                  {filteredGames.map((game) => (
                    <div
                      key={game.game_name}
                      className={`py-2 px-3 cursor-pointer ${selectedGame?.game_name === game.game_name ? 'bg-blue-100' : ''} hover:bg-gray-100`}
                      onClick={() => handleGameSelect(game)}
                    >
                      {game.game_name}
                    </div>
                  ))}
                </div>
              </div>
              {selectedGame && (
                <div className="mb-4">
                  <label className="block text-gray-700 mb-2">Версия</label>
                  <div className="flex flex-col">
                    {versions.map((version) => (
                      <button
                        key={version}
                        className={`py-2 px-3 text-left ${selectedVersion === version ? 'bg-blue-100 text-blue-700' : 'text-gray-700'} hover:bg-gray-100`}
                        onClick={() => handleVersionSelect(version)}
                      >
                        {version}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    );
  }

  // Основной макет с фиксированной боковой панелью
  return (
    <div className="flex min-h-screen bg-gray-100">
      {/* Fixed Sidebar */}
      <div className="fixed top-0 left-0 w-64 h-full bg-white border-r border-gray-200 p-4 flex flex-col z-10 transition-all duration-300">
        <h1 className="text-xl font-bold mb-6">Game Analytics</h1>
        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Режим</label>
          <div className="flex flex-col">
            <button
              className={`py-2 px-4 text-left rounded-md ${mode === 'analysis' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700'} hover:bg-blue-100`}
              onClick={() => handleModeChange('analysis')}
            >
              Анализ
            </button>
            <button
              className={`py-2 px-4 text-left rounded-md ${mode === 'registration' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700'} hover:bg-blue-100`}
              onClick={() => handleModeChange('registration')}
            >
              Регистрация игры
            </button>
          </div>
        </div>
        {mode === 'analysis' && (
          <>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">Игра</label>
              <input
                type="text"
                placeholder="Поиск игры..."
                value={gameSearch}
                onChange={(e) => setGameSearch(e.target.value)}
                className="w-full px-3 py-2 border rounded-md"
              />
              <div className="mt-2 max-h-40 overflow-y-auto">
                {filteredGames.map((game) => (
                  <div
                    key={game.game_name}
                    className={`py-2 px-3 cursor-pointer ${selectedGame?.game_name === game.game_name ? 'bg-blue-100' : ''} hover:bg-gray-100`}
                    onClick={() => handleGameSelect(game)}
                  >
                    {game.game_name}
                  </div>
                ))}
              </div>
            </div>
            {selectedGame && (
              <div className="mb-4">
                <label className="block text-gray-700 mb-2">Версия</label>
                <div className="flex flex-col">
                  {versions.map((version) => (
                    <button
                      key={version}
                      className={`py-2 px-3 text-left ${selectedVersion === version ? 'bg-blue-100 text-blue-700' : 'text-gray-700'} hover:bg-gray-100`}
                      onClick={() => handleVersionSelect(version)}
                    >
                      {version}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Main Content */}
      <div className="flex-1 pl-64 p-6 min-h-screen">
        {mode === 'analysis' && selectedGame && selectedVersion && (
          <>
            {/* Filters */}
            <div className="bg-white p-4 rounded-lg shadow-md mb-6">
              <div className="flex flex-wrap items-start gap-4">
                <div>
                  <label className="block text-gray-700 mb-1">Тип анализа</label>
                  <div className="flex gap-2">
                    <button
                      className={`px-4 py-2 rounded-md ${analysisType === 'general' ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700'}`}
                      onClick={() => handleAnalysisTypeChange('general')}
                    >
                      Общий
                    </button>
                    <button
                      className={`px-4 py-2 rounded-md ${analysisType === 'user' ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700'}`}
                      onClick={() => handleAnalysisTypeChange('user')}
                    >
                      По пользователю
                    </button>
                  </div>
                </div>
                {analysisType === 'general' && (
                  <>
                    <div>
                      <label className="block text-gray-700 mb-1">Целевое поле</label>
                      <select
                        value={selectedField}
                        onChange={(e) => setSelectedField(e.target.value)}
                        className="px-3 py-2 border rounded-md min-w-[150px]"
                      >
                        <option value="">Выберите поле</option>
                        {targetFields.map((field) => (
                          <option key={field} value={field}>{field}</option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-gray-700 mb-1">Группировка</label>
                      <select
                        value={selectedGroupBy}
                        onChange={(e) => setSelectedGroupBy(e.target.value)}
                        className="px-3 py-2 border rounded-md min-w-[150px]"
                      >
                        <option value="">Выберите поле</option>
                        {groupByFields.map((field) => (
                          <option key={field} value={field}>{field}</option>
                        ))}
                      </select>
                    </div>
                  </>
                )}
                {analysisType === 'user' && (
                  <div>
                    <label className="block text-gray-700 mb-1">UserID</label>
                    <input
                      type="number"
                      value={userId}
                      onChange={(e) => setUserId(e.target.value)}
                      className="px-3 py-2 border rounded-md min-w-[150px]"
                      placeholder="Введите UserID"
                    />
                  </div>
                )}
                <div className="mt-0" style={{ marginTop: '28px' }}>
                  <button
                    onClick={runAnalyses}
                    disabled={
                      isLoading ||
                      !selectedVersion ||
                      (analysisType === 'general' && (!selectedField || !selectedGroupBy)) ||
                      (analysisType === 'user' && !userId)
                    }
                    className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 disabled:bg-gray-400"
                  >
                    {isLoading ? 'Анализ...' : 'Запустить анализ'}
                  </button>
                </div>
              </div>
              {error && <div className="mt-4 text-error">{error}</div>}
            </div>

            {/* Results */}
            {analysisResults && (
              <div className="bg-white p-6 rounded-lg shadow-md">
                {analysisType === 'general' ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-10">
                    {Object.entries(analysisResults.analyses).map(([analysisId, analysis], index, array) => (
                      <div
                        key={analysisId}
                        className={`p-6 rounded-lg shadow-md ${array.length % 2 === 1 && index === array.length - 1 ? 'md:col-span-2 md:max-w-2xl md:mx-auto' : 'w-full'}`}
                      >
                        <h2 className="text-lg font-semibold mb-4">{analysis.name}</h2>
                        {renderGeneralChart(analysisId, analysis.result)}
                      </div>
                    ))}
                  </div>
                ) : (
                  <>
                    <h2 className="text-lg font-semibold mb-4">Анализ для пользователя {analysisResults.user_id}</h2>
                    {renderUserCharts(analysisResults.sessions, analysisResults.time_analysis)}
                  </>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;