function validate(values) {
  const errors = {};
  if (!values.name) errors.name = 'Please tell us your name.';
  if (!values.email.includes('@')) errors.email = 'Please check your email address.';
  if (values.password.length < 6) errors.password = 'Please choose a longer password.';
  return errors;
}

if (typeof module !== 'undefined') module.exports = { validate };
