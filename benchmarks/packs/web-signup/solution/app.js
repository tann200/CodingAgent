document.getElementById('signup').addEventListener('submit', (event) => {
  event.preventDefault();
  const values = Object.fromEntries(new FormData(event.target));
  document.getElementById('errors').textContent = Object.values(validate(values)).join(' ');
});
