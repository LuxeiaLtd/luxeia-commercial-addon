// What's new in the facilities app, newest first (the owner, 23 December 2026; docs/ui-kit/whats-new.html).
// Shown once after an update, to each person who hasn't seen it, and any time from the megaphone at the top.
// Every add-on version gets an entry here (tests/test_whats_new.py): lines: [] when nothing changed for
// facilities, so nobody is shown an empty update. Each line is [kind, words], kind New, Better or Fixed;
// a third item, 'luxeia', shows a line to the Luxeia role only. Plain words, as for the guides.
export const WHATS_NEW = [
  {
    version: '0.46.0', date: '2026-12-23', lines: [
      ['New', 'Students can set <b>heating and towel rail schedules</b> on their phone, within the building\'s limits. Your own settings, maintenance mode, the building\'s policies, going away and an empty flat always come first. Each change is in the Log.'],
      ['Better', 'The students\' app has the same four pages as the flat\'s screen, with dimmers where lights dim and the towel rail\'s temperature.'],
      ['New', 'An <b>on/off switch for each heater and towel rail</b> on a flat\'s page. Off stays off until you turn it back on; frost protection still acts.'],
      ['Better', '<b>Colour by</b> has Alerts, and Tenancy and presence (whether a flat is let, and whether someone\'s in), as two. “Let” and “tenancy” replace “occupancy” everywhere.'],
      ['Fixed', 'A flat\'s light buttons change the moment you tap them.'],
      ['Fixed', 'Maintenance › Batteries: every leak sensor lines up, nothing spills off the page.'],
    ],
  },
  {
    version: '0.45.0', date: '2026-12-23', lines: [
      ['New', '<b>A new menu</b>: pages with parts open beneath (the building\'s floor plans and 3D view, each report, each group of settings), alerts and your jobs show their count, and the button at the top folds it to icons.'],
      ['New', '<b>What\'s new</b>: this, once after each update, and any time from the megaphone at the top.'],
      ['New', 'The version and build of the app are under your name. If the building has been updated since this page opened, it says so, with Reload now.'],
      ['Better', 'Cards and buttons stand out more in light mode.'],
      ['Better', 'Messages, Devices, the Log, Ask Luxeia and Maintenance fit the window, with their lists scrolling inside. Maintenance\'s own settings are behind a button.'],
    ],
  },
  {
    version: '0.44.2', date: '2026-12-23', lines: [
      ['Fixed', 'After an update, the app always opens with its new parts, so every page looks as it should.'],
    ],
  },
  {
    version: '0.44.1', date: '2026-12-22', lines: [
      ['Better', 'Safer sign-in and account changes: wrong passwords are limited, and a temporary password works only to choose your own.'],
    ],
  },
  {
    version: '0.44.0', date: '2026-12-22', lines: [
      ['New', '<b>Your account</b>: your picture, details, password, light or dark, text size and the page the app opens on. Click your name.'],
      ['Better', 'Every flat\'s page has the same cards in the same places, with an outline saying what a flat doesn\'t have.'],
    ],
  },
];

// 0.44.10 is newer than 0.44.9
export function newer(a, b) {
  const pa = String(a || '').split('.').map(Number), pb = String(b || '').split('.').map(Number);
  for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
    const x = pa[i] || 0, y = pb[i] || 0;
    if (x !== y) return x > y;
  }
  return false;
}
