import React, { useState, useEffect, useRef } from 'react';
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, Legend, LineChart, Line } from 'recharts';

const GameAnalyticsDashboard = () => {
  const [accessToken, setAccessToken] = useState(null); // Store access token in memory
  const [role, setRole] = useState('');
  const [userId, setUserId] = useState(''); // Store user_id for users
  const [games, setGames] = useState([]);
  const [selectedGame, setSelectedGame] = useState(null);
  const [versions, setVersions] = useState([]);
  const [selectedVersion, setSelectedVersion] = useState('');
  const [targetFields, setTargetFields] = useState([]);
  const [groupByFields, setGroupByFields] = useState([]);
  const [selectedField, setSelectedField] = useState('');
  const [selectedGroupBy, setSelectedGroupBy] = useState('');
  const [analysisType, setAnalysisType] = useState('general');
  const [inputUserId, setInputUserId] = useState(''); // For developer user analysis
  const [analysisResults, setAnalysisResults] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [mode, setMode] = useState('analysis');
  const [gameSearch, setGameSearch] = useState('');
  const [hasAnalysisRun, setHasAnalysisRun] = useState(false);
  const [isUnauthorized, setIsUnauthorized] = useState(false);

  // GameRegistration states
  const [regStep, setRegStep] = useState(1);
  const [regSelectedGame, setRegSelectedGame] = useState('');
  const [regGameName, setRegGameName] = useState('');
  const [regVersion, setRegVersion] = useState('');
  const [regValidationTemplate, setRegValidationTemplate] = useState('');
  const [regSuccess, setRegSuccess] = useState('');
  const [regErrors, setRegErrors] = useState({ game: '', version: '', template: '' });

  const lastAnalysisRef = useRef({ game: null, version: null });

  const defaultValidationTemplate = `{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "Player": {
      "type": "object",
      "properties": {
        "UserID": {"type": "integer"}
      },
      "required": ["UserID"]
    },
    "Device": {},
    "Game": {
      "type": "object",
      "properties": {
        "GameName": {"type": "string"},
        "GameVersion": {"type": "string"}
      },
      "required": ["GameName", "GameVersion"]
    },
    "Session": {
      "type": "object",
      "properties": {
        "SessionResults": {
          "type": "object",
          "properties": {
            "TimeStart": {"type": "string", "format": "date-time"},
            "TimeEnd": {"type": "string", "format": "date-time"},
            "FinalLevel": {"type": "integer"}
          },
          "required": ["TimeStart", "TimeEnd", "FinalLevel"]
        }
      },
      "required": ["SessionResults"]
    },
    "Levels": {}
  },
  "required": ["Player", "Device", "Game", "Session", "Levels"]
}`;

  const formatNumber = (value) => {
    if (value == null || isNaN(value)) return 'Н/Д';
    if (Number.isInteger(value)) return value.toString();
    return Number(value).toFixed(3);
  };

  const refreshAccessToken = async () => {
    try {
      const response = await fetch('http://localhost:8000/refresh-token/', {
        method: 'POST',
        credentials: 'include', // Send HttpOnly cookie
      });
      const data = await response.json();
      if (response.ok) {
        setAccessToken(data.access_token);
        setRole(data.role);
        setUserId(data.user_id || '');
        setIsUnauthorized(false);
        setError('');
        return data.access_token;
      } else {
        throw new Error(data.detail || 'Ошибка обновления токена');
      }
    } catch (err) {
      setError(err.message || 'Ошибка подключения к серверу при обновлении токена');
      setIsUnauthorized(true);
      return null;
    }
  };

  const makeAuthenticatedRequest = async (url, options = {}) => {
    options.headers = {
      ...options.headers,
      Authorization: `Bearer ${accessToken}`,
      'Content-Type': 'application/json',
    };
    options.credentials = 'include'; // Include cookies
    try {
      const response = await fetch(url, options);
      if (response.status === 401 && !isUnauthorized) {
        const newToken = await refreshAccessToken();
        if (newToken) {
          // Retry the request with the new token
          options.headers.Authorization = `Bearer ${newToken}`;
          return await fetch(url, options);
        } else {
          handleUnauthorized();
          throw new Error('Не удалось обновить токен');
        }
      }
      return response;
    } catch (err) {
      throw err;
    }
  };

  const handleLogin = async () => {
    setIsLoading(true);
    setError('');
    setIsUnauthorized(false);
    try {
      const formData = new FormData();
      formData.append('username', username);
      formData.append('password', password);
      const response = await fetch('http://localhost:8000/token', {
        method: 'POST',
        body: formData,
        credentials: 'include', // Include cookies
      });
      const data = await response.json();
      if (response.ok) {
        setAccessToken(data.access_token);
        setRole(data.role);
        setUserId(data.user_id || '');
        setIsLoggedIn(true);
        if (data.role === 'user' && !data.user_id) {
          setError('UserID не получен от сервера. Обратитесь к администратору.');
          setIsLoading(false);
          return;
        }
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

  const handleLogout = () => {
    setAccessToken(null);
    setRole('');
    setUserId('');
    setIsLoggedIn(false);
    setUsername('');
    setPassword('');
    setGames([]);
    setSelectedGame(null);
    setVersions([]);
    setSelectedVersion('');
    setTargetFields([]);
    setGroupByFields([]);
    setSelectedField('');
    setSelectedGroupBy('');
    setInputUserId('');
    setAnalysisResults(null);
    setGameSearch('');
    setMode('analysis');
    setRegStep(1);
    setRegSelectedGame('');
    setRegGameName('');
    setRegVersion('');
    setRegValidationTemplate('');
    setRegSuccess('');
    setRegErrors({ game: '', version: '', template: '' });
    setError('');
    setHasAnalysisRun(false);
    setIsUnauthorized(false);
  };

  const handleUnauthorized = () => {
    setIsUnauthorized(true);
    setError('Сессия истекла. Пожалуйста, войдите снова.');
    handleLogout();
  };

  const fetchGames = async (currentToken) => {
    try {
      const response = await makeAuthenticatedRequest('http://localhost:8000/games/');
      if (response.status === 401) return; // Handled by makeAuthenticatedRequest
      if (response.ok) {
        const data = await response.json();
        setGames(data.games.map((game) => ({ game_name: game.game_name })));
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
      const response = await makeAuthenticatedRequest(`http://localhost:8000/game-versions/${gameName}`);
      if (response.status === 401) return;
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
      const response = await makeAuthenticatedRequest(`http://localhost:8000/game-fields/${gameName}/${version}`);
      if (response.status === 401) return;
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
    setInputUserId('');
    setAnalysisResults(null);
    setHasAnalysisRun(false);
    setError('');
    setGameSearch('');
    if (game) {
      fetchVersions(game.game_name);
    }
  };

  const handleVersionSelect = (version) => {
    setSelectedVersion(version);
    if (selectedGame && version && role === 'developer') {
      fetchGameFields(selectedGame.game_name, version);
    }
    setSelectedField('');
    setSelectedGroupBy('');
    setInputUserId('');
    setAnalysisResults(null);
    setError('');
  };

  const handleAnalysisTypeChange = (type) => {
    setAnalysisType(type);
    setAnalysisResults(null);
    setSelectedField('');
    setSelectedGroupBy('');
    setInputUserId('');
    setError('');
  };

  const runAnalyses = async () => {
    if (isUnauthorized) {
      setError('Сессия истекла. Пожалуйста, войдите снова.');
      return;
    }
    if (!selectedGame || !selectedVersion) {
      setError('Выберите игру и версию');
      return;
    }
    if (role === 'developer') {
      if (analysisType === 'general' && (!selectedField || !selectedGroupBy)) {
        setError('Выберите целевое поле и поле группировки для общего анализа');
        return;
      }
      if (analysisType === 'user' && (!inputUserId || !inputUserId.trim())) {
        setError('Введите корректный UserID');
        return;
      }
    }
    setIsLoading(true);
    setError('');
    try {
      let url;
      let requestBody;
      if (role === 'developer') {
        url = analysisType === 'general'
          ? 'http://localhost:8000/run-all-analyses/'
          : 'http://localhost:8000/run-user-analysis/';
        requestBody = {
          game_name: selectedGame.game_name,
          game_version: selectedVersion,
          ...(analysisType === 'general' && {
            target_field: selectedField,
            group_by_field: selectedGroupBy,
            filter_conditions: null,
          }),
          ...(analysisType === 'user' && { user_id: parseInt(inputUserId) }),
        };
      } else {
        url = 'http://localhost:8000/run-current-user-analysis/';
        if (!userId) {
          setError('UserID не найден. Пожалуйста, войдите снова.');
          setIsLoading(false);
          return;
        }
        requestBody = {
          game_name: selectedGame.game_name,
          game_version: selectedVersion,
          user_id: parseInt(userId),
        };
      }
      const response = await makeAuthenticatedRequest(url, {
        method: 'POST',
        body: JSON.stringify(requestBody),
      });
      if (response.status === 401) return;
      const responseData = await response.json();
      if (response.ok) {
        setAnalysisResults(responseData);
        setHasAnalysisRun(true);
        setError('');
        lastAnalysisRef.current = {
          game: selectedGame?.game_name,
          version: selectedVersion,
        };
      } else {
        const errorDetail = responseData.detail;
        if (Array.isArray(errorDetail)) {
          const errorMessage = errorDetail.map((err) => err.msg).join(', ');
          setError(errorMessage || 'Ошибка выполнения анализа');
        } else {
          setError(errorDetail || 'Ошибка выполнения анализа');
        }
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error('Ошибка запроса:', err);
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    if (
      role === 'user' &&
      selectedGame &&
      selectedVersion &&
      !isLoading &&
      !isUnauthorized &&
      (lastAnalysisRef.current.game !== selectedGame.game_name ||
        lastAnalysisRef.current.version !== selectedVersion)
    ) {
      runAnalyses();
    }
  }, [selectedGame, selectedVersion, role, isLoading, isUnauthorized]);

  const handleModeChange = (newMode) => {
    setMode(newMode);
    setError('');
    setRegSuccess('');
    setRegStep(1);
    if (newMode === 'analysis') {
      setRegSelectedGame('');
      setRegGameName('');
      setRegVersion('');
      setRegValidationTemplate('');
      setRegErrors({ game: '', version: '', template: '' });
    } else if (newMode === 'registration') {
      setSelectedGame(null);
      setSelectedVersion('');
      setVersions([]);
      setTargetFields([]);
      setGroupByFields([]);
      setSelectedField('');
      setSelectedGroupBy('');
      setInputUserId('');
      setAnalysisResults(null);
      setGameSearch('');
    }
  };

  const fetchRegGames = async () => {
    try {
      const response = await makeAuthenticatedRequest('http://localhost:8000/games/');
      if (response.status === 401) return;
      if (response.ok) {
        const data = await response.json();
        setGames(data.games.map((game) => ({ game_name: game.game_name })));
      } else {
        setError('Не удалось загрузить список игр');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    }
  };

  const validateStep = () => {
    const errors = { game: '', version: '', template: '' };
    let isValid = true;
    if (regStep === 1) {
      if (!regSelectedGame && !regGameName) {
        errors.game = 'Выберите существующую игру или укажите название новой';
        isValid = false;
      }
      if (regSelectedGame && regGameName) {
        errors.game = 'Выберите либо существующую игру, либо укажите новое название, но не оба';
        isValid = false;
      }
    } else if (regStep === 2) {
      if (!regVersion) {
        errors.version = 'Укажите версию игры';
        isValid = false;
      } else if (!/^\d+\.\d+\.\d+$/.test(regVersion)) {
        errors.version = 'Версия должна быть в формате X.Y.Z (например, 1.0.0)';
        isValid = false;
      }
    } else if (regStep === 3) {
      if (!regValidationTemplate) {
        errors.template = 'Укажите шаблон валидации';
        isValid = false;
      } else {
        try {
          JSON.parse(regValidationTemplate);
        } catch (e) {
          errors.template = 'Шаблон валидации должен быть валидным JSON';
          isValid = false;
        }
      }
    }
    setRegErrors(errors);
    return isValid;
  };

  const handleNextStep = () => {
    if (validateStep()) {
      setRegStep(regStep + 1);
    }
  };

  const handlePrevStep = () => {
    setRegStep(regStep - 1);
    setError('');
    setRegSuccess('');
  };

  const handleRegister = async () => {
    if (!validateStep()) return;
    if (isUnauthorized) {
      setError('Сессия истекла. Пожалуйста, войдите снова.');
      return;
    }
    setIsLoading(true);
    setError('');
    setRegSuccess('');
    try {
      const validationTemplateObj = JSON.parse(regValidationTemplate);
      const requestBody = {
        game_name: regSelectedGame || regGameName,
        version: regVersion,
        version_validation_template: validationTemplateObj, // Updated to match backend
      };
      const response = await makeAuthenticatedRequest('http://localhost:8000/register-game/', {
        method: 'POST',
        body: JSON.stringify(requestBody),
      });
      if (response.status === 401) return;
      const data = await response.json();
      if (response.ok) {
        setRegSuccess(data.message);
        setRegSelectedGame('');
        setRegGameName('');
        setRegVersion('');
        setRegValidationTemplate('');
        setRegErrors({ game: '', version: '', template: '' });
        await fetchRegGames();
        setRegStep(1);
      } else {
        setError(data.detail || 'Ошибка регистрации');
      }
    } catch (err) {
      setError('Ошибка подключения к серверу');
      console.error(err);
    } finally {
      setIsLoading(false);
    }
  };

  const handleClearForm = () => {
    setRegSelectedGame('');
    setRegGameName('');
    setRegVersion('');
    setRegValidationTemplate('');
    setRegErrors({ game: '', version: '', template: '' });
    setError('');
    setRegSuccess('');
    setRegStep(1);
  };

  const handleUseDefaultTemplate = () => {
    setRegValidationTemplate(defaultValidationTemplate);
    setRegErrors({ ...regErrors, template: '' });
  };

  useEffect(() => {
    const storedToken = localStorage.getItem('token');
    const storedRole = localStorage.getItem('role');
    const storedUserId = localStorage.getItem('user_id');
    if (storedToken && storedRole) {
      setAccessToken(storedToken);
      setRole(storedRole);
      setUserId(storedUserId || '');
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
      return <p className="text-gray-500 mb-4">{timeAnalysis.message}</p>;
    }
    if (!sessions || Object.keys(sessions).length === 0) {
      return <p className="text-gray-500 mb-4">Нет данных для отображения</p>;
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
      return <p className="text-gray-500 mb-4">Нет сессий с временными метками</p>;
    }
    const targetFields = Object.keys(sessionData[0]).filter(
      (key) => key !== 'sessionId' && key !== 'start_time' && key !== 'duration'
    );
    return (
      <div className="space-y-12">
        {timeAnalysis.message && <p className="text-gray-700 mb-4">{timeAnalysis.message}</p>}
        {sessionData.some((data) => data.duration != null) && (
          <div className="chart-container mx-auto">
            <h3 className="text-md font-semibold mb-2 text-center">Длительность сессий (минуты)</h3>
            <LineChart
              width={600}
              height={350}
              data={sessionData.filter((data) => data.duration != null)}
              margin={{ top: 20, right: 20, left: 0, bottom: 5 }}
              style={{ width: '100%', maxWidth: '600px', height: 'auto' }}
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
            <div key={field} className="chart-container mx-auto">
              <h3 className="text-md font-semibold mb-2 text-center">{field}</h3>
              <LineChart
                width={600}
                height={350}
                data={sessionData}
                margin={{ top: 20, right: 20, left: 0, bottom: 5 }}
                style={{ width: '100%', maxWidth: '600px', height: 'auto' }}
              >
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="start_time" />
                <YAxis />
                <Tooltip formatter={(value) => (typeof value === 'number' ? formatNumber(value) : 'Н/Д')} />
                <Legend />
                {sessionData.some((data) => typeof data[field] === 'number') ? (
                  <Line type="monotone" dataKey={field} stroke="#1a73e8" />
                ) : (
                  <text x={50} y={50} fill="#888">Данные для {field} не числовые</text>
                )}
              </LineChart>
            </div>
          ))
        ) : (
          <p className="text-gray-500 mb-4 text-center">Нет целевых полей для отображения</p>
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
            <label className="block text-gray-700 mb-2" htmlFor="username">
              Имя пользователя
            </label>
            <input
              id="username"
              type="text"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="w-full px-3 py-2 border rounded-md"
            />
          </div>
          <div className="mb-6">
            <label className="block text-gray-700 mb-2" htmlFor="password">
              Пароль
            </label>
            <input
              id="password"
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
            className="w-full bg-blue-500 text-white py-2 rounded-md hover:bg-blue-600 disabled:bg-gray-400"
          >
            {isLoading ? 'Вход...' : 'Войти'}
          </button>
        </div>
      </div>
    );
  }

  const renderAnalysisContent = () => {
    if (!selectedGame || !selectedVersion) {
      return (
        <div className="w-80 bg-white border border-gray-200 p-4 rounded-lg shadow-md transition-all duration-300 mx-auto">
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
                  className={
                    'py-2 px-3 cursor-pointer rounded-md ' +
                    (selectedGame?.game_name === game.game_name
                      ? 'bg-blue-100 text-gray-700'
                      : 'bg-transparent text-gray-700') +
                    ' hover:bg-blue-200'
                  }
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
                    className={
                      'py-2 px-3 text-left rounded-md ' +
                      (selectedVersion === version
                        ? 'bg-blue-100 text-gray-700'
                        : 'bg-transparent text-gray-700') +
                      ' hover:bg-blue-200'
                    }
                    onClick={() => handleVersionSelect(version)}
                  >
                    {version}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      );
    }
    return (
      <div className="flex flex-col items-center w-full">
        {role === 'developer' && (
          <div className="bg-white p-4 rounded-lg shadow-md mb-6 w-full max-w-5xl">
            <div className="flex flex-wrap items-start gap-4">
              <div>
                <label className="block text-gray-700 mb-1">Тип анализа</label>
                <div className="flex gap-2">
                  <button
                    className={
                      'px-4 py-2 rounded-md ' +
                      (analysisType === 'general' ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700')
                    }
                    onClick={() => handleAnalysisTypeChange('general')}
                  >
                    Общий
                  </button>
                  <button
                    className={
                      'px-4 py-2 rounded-md ' +
                      (analysisType === 'user' ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700')
                    }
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
                        <option key={field} value={field}>
                          {field}
                        </option>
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
                        <option key={field} value={field}>
                          {field}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              )}
              {analysisType === 'user' && (
                <div>
                  <label className="block text-gray-700 mb-1">UserID</label>
                  <input
                    type="text"
                    value={inputUserId}
                    onChange={(e) => setInputUserId(e.target.value)}
                    className="px-3 py-2 border rounded-md min-w-[150px]"
                    placeholder="Введите UserID"
                  />
                </div>
              )}
              <div style={{ marginTop: '28px' }}>
                <button
                  onClick={runAnalyses}
                  disabled={isLoading || !selectedVersion || isUnauthorized}
                  className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 disabled:bg-gray-400"
                >
                  {isLoading ? 'Анализ...' : 'Запустить анализ'}
                </button>
              </div>
            </div>
            {error && <div className="mt-4 text-red-500">{error}</div>}
          </div>
        )}
        {role === 'user' && isLoading && (
          <div className="text-gray-700 mb-4">Выполняется анализ...</div>
        )}
        {error && <div className="mb-4 text-red-500">{error}</div>}
        {analysisResults && (
          <div className="w-full max-w-5xl">
            {analysisType === 'general' && role === 'developer' ? (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-y-10 gap-x-4">
                {Object.entries(analysisResults.analyses).map(([analysisId, analysis], index) => (
                  <div
                    key={analysisId}
                    className={
                      'p-6 rounded-lg shadow-md max-w-lg mx-auto ' +
                      (Object.keys(analysisResults.analyses).length % 2 === 1 &&
                      index === Object.keys(analysisResults.analyses).length - 1
                        ? 'md:col-span-2 md:max-w-lg md:mx-auto'
                        : '')
                    }
                  >
                    <h2 className="text-lg font-semibold mb-4">{analysis.name}</h2>
                    {renderGeneralChart(analysisId, analysis.result)}
                  </div>
                ))}
              </div>
            ) : (
              <div className="bg-white p-6 rounded-lg shadow-md">
                <h2 className="text-lg font-semibold mb-4 text-center">
                  Анализ для{' '}
                  {role === 'user' ? 'текущего пользователя' : `пользователя ${analysisResults.user_id}`}
                </h2>
                {renderUserCharts(analysisResults.sessions, analysisResults.time_analysis)}
              </div>
            )}
          </div>
        )}
      </div>
    );
  };

  const renderRegistrationContent = () => {
    return (
      <div className="bg-white p-8 rounded-lg shadow-md w-full max-w-2xl transition-all duration-300">
        <h1 className="text-2xl font-bold mb-6 text-center">Регистрация игры или версии</h1>
        <div className="flex justify-between mb-8">
          {[1, 2, 3, 4].map((step) => (
            <div key={step} className="flex-1 text-center">
              <div
                className={
                  'inline-block w-8 h-8 rounded-full mb-2 ' +
                  (regStep >= step ? 'bg-blue-500 text-white' : 'bg-gray-200 text-gray-700')
                }
              >
                {step}
              </div>
              <p className="text-sm text-gray-700">
                {step === 1 ? 'Выбор игры' : step === 2 ? 'Версия' : step === 3 ? 'Шаблон' : 'Подтверждение'}
              </p>
            </div>
          ))}
        </div>
        {regStep === 1 && (
          <div className="mb-6">
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">
                Выберите существующую игру (для новой версии)
                <span className="ml-2 text-gray-500 text-sm">
                  (Выберите игру из списка, если хотите добавить новую версию)
                </span>
              </label>
              <select
                value={regSelectedGame}
                onChange={(e) => {
                  setRegSelectedGame(e.target.value);
                  setRegGameName('');
                  setRegErrors({ ...regErrors, game: '' });
                }}
                className="w-full px-3 py-2 border rounded-md"
                disabled={regGameName}
              >
                <option value="">-- Выберите игру --</option>
                {games.map((game, index) => (
                  <option key={index} value={game.game_name}>
                    {game.game_name}
                  </option>
                ))}
              </select>
            </div>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">
                Название новой игры (если не выбрана существующая)
                <span className="ml-2 text-gray-500 text-sm">
                  (Введите название, если хотите зарегистрировать новую игру)
                </span>
              </label>
              <input
                type="text"
                value={regGameName}
                onChange={(e) => {
                  setRegGameName(e.target.value);
                  setRegSelectedGame('');
                  setRegErrors({ ...regErrors, game: '' });
                }}
                className="w-full px-3 py-2 border rounded-md"
                placeholder="Введите название игры"
                disabled={regSelectedGame}
              />
            </div>
            {regErrors.game && <div className="text-red-500 text-sm mt-1">{regErrors.game}</div>}
            <div className="flex justify-end">
              <button
                onClick={handleNextStep}
                className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
              >
                Далее
              </button>
            </div>
          </div>
        )}
        {regStep === 2 && (
          <div className="mb-6">
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">
                Версия
                <span className="ml-2 text-gray-500 text-sm">
                  (Формат: X.Y.Z, например, 1.0.0)
                </span>
              </label>
              <input
                type="text"
                value={regVersion}
                onChange={(e) => {
                  setRegVersion(e.target.value);
                  setRegErrors({ ...regErrors, version: '' });
                }}
                className="w-full px-3 py-2 border rounded-md"
                placeholder="Введите версию (например, 1.0.0)"
              />
            </div>
            {regErrors.version && <div className="text-red-500 text-sm mt-1">{regErrors.version}</div>}
            <div className="flex justify-between">
              <button
                onClick={handlePrevStep}
                className="px-4 py-2 bg-gray-500 text-white rounded-md hover:bg-gray-600"
              >
                Назад
              </button>
              <button
                onClick={handleNextStep}
                className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
              >
                Далее
              </button>
            </div>
          </div>
        )}
        {regStep === 3 && (
          <div className="mb-6">
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">
                Шаблон валидации (JSON)
                <span className="ml-2 text-gray-500 text-sm">
                  (Укажите JSON-схему для валидации данных игры)
                </span>
              </label>
              <textarea
                value={regValidationTemplate}
                onChange={(e) => {
                  setRegValidationTemplate(e.target.value);
                  setRegErrors({ ...regErrors, template: '' });
                }}
                className="w-full px-3 py-2 border rounded-md text-sm"
                rows="10"
                placeholder="Введите JSON-схему"
              />
              <button
                onClick={handleUseDefaultTemplate}
                className="mt-2 text-blue-500 hover:underline text-sm"
              >
                Использовать пример шаблона
              </button>
            </div>
            {regErrors.template && <div className="text-red-500 text-sm mt-1">{regErrors.template}</div>}
            <div className="flex justify-between">
              <button
                onClick={handlePrevStep}
                className="px-4 py-2 bg-gray-500 text-white rounded-md hover:bg-gray-600"
              >
                Назад
              </button>
              <button
                onClick={handleNextStep}
                className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600"
              >
                Далее
              </button>
            </div>
          </div>
        )}
        {regStep === 4 && (
          <div className="mb-6">
            <div className="mb-4">
              <h2 className="text-lg font-semibold mb-2">Подтверждение</h2>
              <p className="text-gray-700 mb-2">
                <strong>Игра:</strong> {regSelectedGame || regGameName}
              </p>
              <p className="text-gray-700 mb-2">
                <strong>Версия:</strong> {regVersion}
              </p>
              <p className="text-gray-700 mb-2">
                <strong>Шаблон валидации:</strong>
              </p>
              <pre className="bg-gray-100 p-2 rounded-md text-sm overflow-auto max-h-40">
                {regValidationTemplate}
              </pre>
            </div>
            {error && <div className="mb-4 text-red-500">{error}</div>}
            {regSuccess && <div className="mb-4 text-green-500 animate-fade-in">{regSuccess}</div>}
            <div className="flex justify-between">
              <button
                onClick={handlePrevStep}
                className="px-4 py-2 bg-gray-500 text-white rounded-md hover:bg-gray-600"
              >
                Назад
              </button>
              <div className="flex space-x-2">
                <button
                  onClick={handleClearForm}
                  className="px-4 py-2 bg-gray-200 text-gray-700 rounded-md hover:bg-gray-300"
                >
                  Очистить
                </button>
                <button
                  onClick={handleRegister}
                  disabled={isLoading}
                  className="px-4 py-2 bg-blue-500 text-white rounded-md hover:bg-blue-600 disabled:bg-gray-400"
                >
                  {isLoading ? 'Регистрация...' : 'Зарегистрировать'}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="flex min-h-screen bg-gray-100">
      <div className="fixed top-0 left-0 w-64 h-full bg-white border-r border-gray-200 p-4 flex flex-col z-10 transition-all duration-300">
        <h1 className="text-xl font-bold mb-6">Game Analytics</h1>
        <div className="mb-4">
          <label className="block text-gray-700 mb-2">Режим</label>
          <div className="flex flex-col">
            <button
              className={
                'py-2 px-4 text-left rounded-md ' +
                (mode === 'analysis' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700') +
                ' hover:bg-blue-100'
              }
              onClick={() => handleModeChange('analysis')}
            >
              {role === 'user' ? 'Анализ пользователя' : 'Анализ'}
            </button>
            {role === 'developer' && (
              <button
                className={
                  'py-2 px-4 text-left rounded-md ' +
                  (mode === 'registration' ? 'bg-blue-500 text-white' : 'bg-transparent text-gray-700') +
                  ' hover:bg-blue-100'
                }
                onClick={() => handleModeChange('registration')}
              >
                Регистрация игры
              </button>
            )}
          </div>
        </div>
        {mode === 'analysis' && selectedGame && selectedVersion && (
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
                    className={
                      'py-2 px-3 cursor-pointer rounded-md ' +
                      (selectedGame?.game_name === game.game_name
                        ? 'bg-blue-100 text-gray-700'
                        : 'bg-transparent text-gray-700') +
                      ' hover:bg-gray-100'
                    }
                    onClick={() => handleGameSelect(game)}
                  >
                    {game.game_name}
                  </div>
                ))}
              </div>
            </div>
            <div className="mb-4">
              <label className="block text-gray-700 mb-2">Версия</label>
              <div className="flex flex-col">
                {versions.map((version) => (
                  <button
                    key={version}
                    className={
                      'py-2 px-3 text-left rounded-md ' +
                      (selectedVersion === version
                        ? 'bg-blue-100 text-gray-700'
                        : 'bg-transparent text-gray-700') +
                      ' hover:bg-gray-100'
                    }
                    onClick={() => handleVersionSelect(version)}
                  >
                    {version}
                  </button>
                ))}
              </div>
            </div>
          </>
        )}
        {isLoggedIn && (
          <div className="mt-auto">
            <button
              onClick={handleLogout}
              className="w-full py-2 px-4 bg-red-500 text-white rounded-md hover:bg-red-600 transition-colors duration-200 text-left"
              aria-label="Выйти из системы"
            >
              Выйти
            </button>
          </div>
        )}
      </div>
      <div className="flex-1 pl-64 p-6 min-h-screen flex justify-center">
        {mode === 'analysis' ? renderAnalysisContent() : renderRegistrationContent()}
      </div>
    </div>
  );
};

export default GameAnalyticsDashboard;