Our sign-up page (`index.html`, `style.css`, `validate.js`, `app.js`) has these problems. Please repair them and keep the look and the names of the classes, fields and files.

1. People who use a screen reader do not hear what the fields are for. Give every input its own visible `<label>`; the placeholders alone are not enough. Error messages (`#errors`) must be read out when they appear.
2. The hint under the password (`.hint`) and the text on the button are hard to read. Their contrast to the background behind them must be at least 4.5 to 1. The background of the card is white. Write the colors in `style.css` as hex values.
3. On a phone the page is tiny and the card is cut off on the right. It has to fit any screen from 320 px width, and stay at most 640 px wide on large ones.
4. The page has no title and does not say which language it is in (English). The headings must go down one level at a time, with exactly one `<h1>`.
5. `validate(values)` in `validate.js` gets `{ name, email, password }` (texts) and returns an object with one message for every wrong field and nothing for the right ones, so `{}` when all is fine. It lets wrong input pass:
   - `name` must contain something other than spaces.
   - `email` needs exactly one `@`, something before it, and after it a domain with a dot that is neither its first nor its last character. No spaces inside; spaces around it do not matter.
   - `password` needs at least 10 characters and at least one digit. Spaces count as characters.
