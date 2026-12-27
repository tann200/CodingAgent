function validate(values) {
  const errors = {};
  if (!values.name.trim()) errors.name = 'Please tell us your name.';
  if (!/^[^\s@]+@[^\s@.](?:[^\s@]*\.)[^\s@]*[^\s@.]$|^[^\s@]+@[^\s@.]\.[^\s@.]$/.test(values.email.trim())) errors.email = 'Please check your email address.';
  if (values.password.length < 10 || !/\d/.test(values.password)) errors.password = 'Please choose a longer password.';
  return errors;
}

if (typeof module !== 'undefined') module.exports = { validate };
