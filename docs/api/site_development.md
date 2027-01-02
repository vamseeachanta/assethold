# site_development

Schedule, recovery and development finance for a small building project.

- `schedule`: puts dates on a week-number chart, forecasts from real progress, shows which delays move the end, and searches every combination of recovery options.
- `finance`: cost, income, yield on cost, loan interest and the cost of one week of delay. It shows numbers and gives no advice.

The example in `examples/site_development/example_plaza.json` is invented.

## Schedule

::: assethold.modules.site_development.schedule
    options:
      show_root_heading: true
      show_source: true
      docstring_style: google

## Finance

::: assethold.modules.site_development.finance
    options:
      show_root_heading: true
      show_source: true
      docstring_style: google
