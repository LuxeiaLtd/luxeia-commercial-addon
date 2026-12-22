// The flat screen's words in each language (the owner, 22 December 2026: the languages most common
// among UK students that could be translated with confidence). The flat has one language, set from its
// screen or the tenant's phone (the floor's language.set); this screen's own text size is separate.
//
// EN is every English string the screen says; each language's file (lang/<code>.js) has the same
// strings in the same order (tests/test_screen_i18n.py checks they line up, placeholders and all).
// Anything not found (a building's own message, a device's name) shows as it came.
import zhHans from './lang/zh-Hans.js';
import zhHant from './lang/zh-Hant.js';
import hi from './lang/hi.js';
import ur from './lang/ur.js';
import ar from './lang/ar.js';
import es from './lang/es.js';
import fr from './lang/fr.js';
import de from './lang/de.js';
import it from './lang/it.js';
import pt from './lang/pt.js';

// [code, its own name], in the order the screen offers them
export const LANGS = [['en', 'English'], ['zh-Hans', '简体中文'], ['zh-Hant', '繁體中文'], ['hi', 'हिन्दी'], ['ur', 'اردو'], ['ar', 'العربية'],
  ['es', 'Español'], ['fr', 'Français'], ['de', 'Deutsch'], ['it', 'Italiano'], ['pt', 'Português']];
export const RTL = new Set(['ar', 'ur']);
const LOCALES = { en: 'en-GB', 'zh-Hans': 'zh-CN', 'zh-Hant': 'zh-TW', hi: 'hi-IN', ur: 'ur-PK', ar: 'ar', es: 'es-ES', fr: 'fr-FR', de: 'de-DE', it: 'it-IT', pt: 'pt-PT' };

export const EN = [
  "Sent {time}, {day}",
  "Important",
  "Message",
  "Boost for {m} min",
  "Fresh air",
  "The air is damp",
  "The air's getting stale",
  "Boost the fresh air for 30 minutes, or open a window for a few minutes. Fresh air helps you sleep and keeps damp away.",
  "Open a window for a few minutes. Fresh air helps you sleep and keeps damp away.",
  "Not now",
  "Urgent",
  "For your information",
  "Water under your shower",
  "Building management have been told and are on their way.",
  "Turn the shower off and don't run any taps.",
  "Mop up what you can with a towel.",
  "If water keeps coming, turn it off at your flat's stopcock.",
  "Building management will check the flat and make it safe. You don't need to do anything else.",
  "The water to your flat has been turned off to stop a leak. Building management know and are on their way.",
  "Leave the bathroom door open so it dries.",
  "Building management will check the flat and turn the water back on once it's dry. You don't need to do anything else.",
  "Your water is off",
  "The water to your flat is turned off. Building management know and will turn it back on once it's safe.",
  "Your flat is damp",
  "The air has been damp for hours. Boost the fresh air or open a window for a while.",
  "Your heating isn't responding",
  "Building management have been told.",
  "Water has been running for a while",
  "Check no tap or shower is left on. Building management have been told.",
  "What happens next",
  "Got it",
  "Can't reach the building's system right now. Try again in a moment.",
  "No response from {name}. It may be switched off at the wall.",
  "{name} isn't responding. Check it's switched on at the wall.",
  "The heating can be set between {low} and {high}.",
  "Welcome to your new home",
  "Hello {name}",
  "Welcome",
  "This screen runs your flat: the lights, the heating, fresh air and more. First, which language would you like?",
  "Next",
  "{n} of {all} · {what}",
  "Done",
  "Skip",
  "Flat {flat}",
  "Empty flat",
  "Reconnecting…",
  "Can't reach the building's system. Trying again… The wall switches still work.",
  "Back to away",
  "Still away until {day}. Back to the away settings at {time}",
  "Inside your flat",
  "Back on {day}",
  "{page}, {n} new messages",
  "Language and display",
  "Not responding",
  "Turning on…",
  "Turning off…",
  "On",
  "Off",
  "The heating isn't responding",
  "Set by building management",
  "Room {deg} · set for an empty flat",
  "Set for an empty flat",
  "Setting…",
  "Set to {deg}",
  "Warming up",
  "room {deg}",
  "Room {deg} · just right",
  "Room {deg}",
  "up to {deg}",
  "Boosting · Stop",
  "Stop the boost",
  "Ends by itself at {time}",
  "Building management",
  "Clearing the air",
  "Boosting",
  "After a shower",
  "Normal",
  "1 hour",
  "{n} hours",
  "{n} min",
  "On for {time}",
  "Turn off",
  "Goes off by itself at {time}",
  "Reads {deg}",
  "Turns off by itself at {time}",
  "On until you turn it off",
  "A tap warms it for {time}",
  "Until {time}",
  "By building management, for a few minutes",
  "After a shower, until the air is dry",
  "Temperature",
  "Humidity",
  "open a window",
  "Stuffy",
  "Fresh",
  "Air quality",
  "Working out your figures…",
  "Compared with the average flat on your floor once there are figures for both",
  "About the same as the average flat on your floor",
  "litres",
  "Today",
  "Electricity each day this week and last",
  "Electricity each day, kWh",
  "Day",
  "This week",
  "Last week",
  "New message",
  "No messages from building management just now.",
  "Water off",
  "Water on",
  "A leak was found",
  "Turned off by building management",
  "No leaks",
  "All the lights are already off.",
  "The heating is set by building management.",
  "While the flat is empty, the building sets the heating.",
  "The heating isn't responding. Building management have been told.",
  "The ventilation is set by building management.",
  "The ventilation isn't responding. Building management have been told.",
  "Building management are clearing the air for a few minutes. Boost works again after.",
  "The towel rail isn't responding. Building management have been told.",
  "While the flat is empty, the towel rail is kept off.",
  "Choose a day after today.",
  "Boosting the fresh air.",
  "Welcome back. Your flat is back to your own settings.",
  "Sent. Facilities have it with your flat number, and they'll be in touch.",
  "Set up this screen",
  "In the facilities app, open this flat, choose Set up its screen and type this code. Or scan the square with a phone.",
  "Can't reach the building's system",
  "Trying again…",
  "Opening…",
  "Tap a light to switch it",
  "Your wall switches work too. All off switches every light off at once, handy when you go out.",
  "Your lights",
  "Your heating",
  "Tap − or + to choose your temperature. The building keeps your flat there.",
  "Heating",
  "Boost clears steam and smells quickly. It also boosts by itself after a shower.",
  "Your flat on your phone",
  "The Building page has messages from building management, your phone app and Report a problem.",
  "Building",
  "Water or a leak",
  "Lights",
  "Towel rail",
  "Something else",
  "Can't reach the building's system for a set-up code yet. Trying again…",
  "Getting a set-up code…",
  "All off",
  "There's nothing in this flat to control from here yet.",
  "Your room",
  "Going away?",
  "The building looks after your flat while you're gone, warm again for when you're back",
  "Set it up",
  "Electricity today",
  "Water today",
  "Electricity this week, kWh",
  "Messages from building management",
  "Scan with your camera, then sign in with your tenancy email",
  "Report a problem",
  "Facilities get it straight away",
  "Home",
  "Comfort",
  "Energy",
  "You're away",
  "Your flat is now under automatic control, looked after by building management.",
  "Use the controls",
  "Away stays on",
  "I'm back",
  "End away now",
  "A message from your building",
  "Next message",
  "What's the problem?",
  "Facilities get it with your flat number. For an emergency, call the number by your door.",
  "Back on",
  "While you're away the building looks after your flat: the heating kept low so it doesn't get cold or damp, the towel rail and lights off, and warm again the day before you're back.",
  "Start going away",
  "Language · for your flat: your screen and your phone app",
  "Text size · this screen",
  "Display · this screen",
  "Changing the language here changes it in your phone app too, and the other way round.",
  "Lower the heating",
  "Raise the heating",
  "QR code for the students' phone app",
  "Pages",
  "Set-up code",
  "QR code to set up this screen from a phone",
  "Close",
  "A day earlier",
  "A day later",
  "Water was detected under your shower. The water to your flat has been turned off and building management have been told.",
  "The water to your flat is turned off. Building management know.",
  "Your flat is damp. Open a window or boost the ventilation.",
  "Your radiator isn't responding. Building management have been told.",
  "Water has been running for a while with nobody detected at home. Building management have been told.",
  "Water was detected under your shower. Building management have been told.",
  "This flat is empty.",
  "Set by building management.",
  "Only building management can do that.",
  "That language isn't available yet.",
  "Standard",
  "Larger",
  "Largest",
  "High contrast",
  "Less motion",
  "{pct}% less electricity than the average flat on your floor",
  "{pct}% more electricity than the average flat on your floor",
  "{pct}% less water than the average flat on your floor",
  "{pct}% more water than the average flat on your floor"
];
const INDEX = new Map(EN.map((x, i) => [x, i]));
const BY = { 'zh-Hans': zhHans, 'zh-Hant': zhHant, hi, ur, ar, es, fr, de, it, pt };

let lang = 'en';
export function getLang() { return lang; }
export function locale(code = lang) { return LOCALES[code] || 'en-GB'; }
// True if the language changed
export function setLang(code) {
  const next = LOCALES[code] ? code : 'en';
  if (next === lang) return false;
  lang = next;
  return true;
}
// A string in the flat's language (or `inLang`), with {placeholders} filled in
export function t(en, vars = {}, inLang = lang) {
  const i = INDEX.get(en);
  const list = BY[inLang];
  const out = (i !== undefined && list && list[i]) || en;
  return out.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
}
// The page's fixed words (data-t, and data-t-label for a screen reader's name), kept in English in data-en
export function translateStatic(root) {
  for (const el of root.querySelectorAll('[data-t]')) {
    if (!el.dataset.en) el.dataset.en = el.textContent.trim();
    el.textContent = t(el.dataset.en);
  }
  for (const el of root.querySelectorAll('[data-t-label]')) {
    if (!el.dataset.enLabel) el.dataset.enLabel = el.getAttribute('aria-label');
    el.setAttribute('aria-label', t(el.dataset.enLabel));
  }
}
