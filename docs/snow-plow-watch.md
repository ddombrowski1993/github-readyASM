# Checking stores for snow

Open **Daily Operations → Weather Outlook**. Confirm your workspace or choose an authorized managed area scope. Choose **Check snowfall**. You can keep working with the team forecast below while the store check runs. A running count is provisional until the check finishes.

## Read the result

The watch looks for new snow totaling at least two inches within a rolling 24 hours. It combines consecutive forecast periods across midnight. Times use the store’s local time zone.

| Color | Peak forecast within 24 hours |
| --- | --- |
| Yellow | At least 2 inches and under 3 |
| Orange | At least 3 inches and under 4 |
| Red | 4 inches or more |

- The headline counts distinct store numbers across your scope. Each contributes to one color at its highest forecast level. A store in two managed workspaces counts once. Records checked can exceed the store count.
- **Trigger day** selects the local date when a storm is first forecast to reach two inches. The time shown is the end of that forecast period. Snow could reach two inches earlier within the period. Peak accumulation can follow later. Separate storms can appear under the same store.
- Choose a city to see its counts, then choose a color to focus on those stores. **All cities** brings back the full area. Use **Store city** to find locations with no alerts.
- Each colored cell on the heat map represents a National Weather Service forecast grid cell containing a displayed store. Tap a cell for its store numbers or a pin for an individual address and timing. **Locate** zooms to a lot. Use **Full screen** to see more of the map.
- **Next 24 hours** counts stores with continuous forecast data. The number above it counts stores reaching two inches. Expand **Forecasts end at different times** to see how far each forecast goes. A shorter forecast alone does not mean a store needs correction.
- Areas without shading may lack stores or data. **Include stores below 2″ or unknown** shows the remaining locations. A store outside the forecast period for the selected day has an unknown risk. Expand **Incomplete coverage** and then a reason to see the affected stores. Check those lots separately.
- Confirm actual accumulation and service needs with the local plow provider. The watch estimates new snow. It cannot measure conditions on pavement, dispatch a vendor or change schedules. Use **Refresh snow** for another check. Checks run when requested, with no background notifications.

## Coverage and source

The check includes all active stores in the selected scope with or without a BET assignment. It requires access to Weather and Stores. Team filters apply only to the separate team forecast. No extra anchors are required. City names come from inventory. When a city is missing, “Near” indicates the nearest community supplied by the forecast service.

The [National Weather Service API](https://www.weather.gov/documentation/services-web-api) receives rounded store coordinates for grid lookup. Only public point and grid data are cached on the server. Point mappings refresh daily and grid data refreshes every 30 minutes. Store numbers, addresses, employee details, schedules and account names stay out of forecast requests.

The [grid forecast](https://weather-gov.github.io/api/gridpoints) supplies snowfall amounts over time intervals. The check uses whole, adjacent intervals for up to seven days, including the current interval. It excludes past intervals and refuses to bridge data gaps. A forecast issued over 24 hours ago is treated as unavailable. The outlook flags missing locations, unavailable data, gaps and forecasts with less than 24 hours remaining. The selected day count requires coverage through local midnight for that day. Each color is based on the unrounded total. Amounts shown are truncated to hundredths of an inch to avoid rounding up into another band.

[Watch video 19](../prototype/public/training/19.mp4) or [read the captions](../prototype/public/training/19.vtt). The demonstration uses fictional stores and amounts in northeast Ohio.
