// Translations of the page. English is written in the page itself; each other
// file in this folder adds one language: a map from the English text to its
// translation. A text with no translation stays English.
// The object given to i18nAdd() is strict JSON (double quotes, no comma after
// the last pair, no comments inside it): the scripts in tools/showcase/ read
// the same files to draw the pictures of each language.
const I18N = { names: { en: "English" }, texts: { en: {} } };
function i18nAdd(code, name, texts) { I18N.names[code] = name; I18N.texts[code] = texts; }
