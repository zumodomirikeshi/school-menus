# School menus → calendar feeds

A GitHub Action runs once a day. It pulls school breakfast and lunch menus from
schoolnutritionandfitness.com and publishes them as `.ics` calendar feeds
that Google Calendar (or any calendar app) can subscribe to.

This is unofficial. It reads the same data the menu website uses, so it may
stop working if the vendor changes their site.

## Calendar links

Subscribe in Google Calendar on the web: **Other calendars → + → From URL**.

| Calendar | Link |
| --- | --- |
| Parkdale Breakfast | https://zumodomirikeshi.github.io/school-menus/calendars/parkdale-breakfast.ics |
| Parkdale Lunch | https://zumodomirikeshi.github.io/school-menus/calendars/parkdale-lunch.ics |

These links need GitHub Pages turned on: **Settings → Pages → Deploy from a
branch → main / (root)**.

## Adding or changing a menu

Edit `menus.json`. Each entry is one calendar:

| Field | Meaning |
| --- | --- |
| `file` | file name created in `calendars/` |
| `calendar_name` | name shown in your calendar app |
| `school` | part of the school's name as the menu site spells it |
| `meal` | part of the menu's name, e.g. `Breakfast` or `Lunch` |
| `menu_type_id` | optional; use this instead of `school`/`meal` if those match more than one menu |
| `start`, `minutes` | event time (24-hour) and length |

To see every school and menu in the district, go to **Actions → Update menu
calendars → Run workflow**, tick **"Just list every school and menu"**, and
read the run's log.

To run the update right away instead of waiting for the nightly run, use the same
**Run workflow** button with the box unticked.
