import('./main.js').catch((error) => {
  const status = document.getElementById('sceneStatus');
  if (status) status.textContent = `Не удалось открыть редактор: ${error.message}`;
  console.error(error);
});
