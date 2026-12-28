# Checking stores for snow

Open **Daily Operations → Weather Outlook**. Confirm your workspace or choose an authorized managed area scope. Pick **Snow outlook** and choose **Check snowfall**. After the first check, changing the outlook automatically refreshes the results. You can keep working with the team forecast below while the store check runs. A running count is provisional until the check finishes.

Choose **24 hours** for the next shift, **48 hours** for tomorrow or any duration from **3 to 14 days** for advance planning. The default is **7 days**. Each duration starts when you check. A longer outlook looks for more storms. It still takes two inches within a single 24-hour period to trigger a color.

## Read the result

The watch looks for new snow totaling at least two inches within a rolling 24 hours. It combines consecutive forecast periods across midnight. Times use the store’s local time zone. During the spring clock change, a 24-hour check started late Saturday can reach early Monday. The selected-day coverage includes the portion of Monday inside that window.

| Color | Peak forecast within 24 hours |
| --- | --- |
| Yellow | At least 2 inches and under 3 |
| Orange | At least 3 inches and under 4 |
| Red | 4 inches or more |

- The headline counts distinct store numbers across your scope. Each contributes to one color at its highest forecast level. A store in two managed workspaces counts once. Records checked can exceed the store count.
- **Trigger day** selects the local date when a storm is first forecast to reach two inches. The time shown is the end of that forecast period. Snow could reach two inches earlier within the period. Peak accumulation can follow later. Separate storms can appear under the same store.
- Choose a city to see its counts, then choose a color to focus on those stores. **All cities** brings back the full area. Use **Store city** to find locations with no alerts.
- Each shaded cell on the heat map represents a National Weather Service forecast grid cell containing a displayed store. Tap a cell for its store numbers or a pin for an individual address and timing. **Model estimate** marks peaks using a coarser regional forecast after the local data ends. These appear as pins only. **Locate** zooms to a lot. Use **Full screen** to see more of the map.
- **Next 24 hours** and **Full** count stores with continuous data for each period. The headline counts stores reaching two inches. Expand **Forecasts end at different times** to see how far each forecast goes. A shorter forecast alone does not mean a store needs correction. If a forecast period straddles your outlook cutoff, the check leaves its snowfall out of the total. Choose a longer outlook to see the complete period.
- Areas without shading may lack stores or data. **Include stores below 2″ or unknown** shows the remaining locations. A store outside the forecast period for the selected day has an unknown risk. Expand **Incomplete coverage** and then a reason to see the affected stores. Check those lots separately.
- Confirm actual accumulation and service needs with the local plow provider. The watch estimates new snow. It cannot measure conditions on pavement, dispatch a vendor or change schedules. Use **Refresh snow** for another check. Checks run when requested, with no background notifications.

## Coverage and source

The check includes all active stores in the selected scope with or without a BET assignment. It requires access to Weather and Stores. Team filters apply only to the separate team forecast. No extra anchors are required. City names come from inventory. When a city is missing, “Near” indicates the nearest community supplied by the forecast service.

For the separate team forecast, check each team's city and state in the employee directory. If the city lookup returns only matches outside the saved state, Weather Outlook flags the area as unavailable. The BET scheduler also skips its nearby-distance filter when it cannot verify the team location.

The [National Weather Service API](https://www.weather.gov/documentation/services-web-api) receives rounded store coordinates for grid lookup. Only public point and grid data are cached on the server. Point mappings refresh daily and grid data refreshes every 30 minutes. Store numbers, addresses, employee details, schedules and account names stay out of forecast requests.

The [grid forecast](https://weather-gov.github.io/api/gridpoints) supplies snowfall amounts over time intervals. The check uses whole, adjacent intervals, including the current interval. It excludes past intervals and refuses to bridge data gaps. A local forecast issued over 24 hours ago is treated as unavailable. The outlook flags missing locations, unavailable data, gaps and forecasts with less than 24 hours remaining. The selected day count requires coverage of the part of that local day within your outlook. Each color is based on the unrounded total. Amounts shown are truncated to hundredths of an inch to avoid rounding up into another band.

### Beyond the local forecast

Local forecasts can cover different amounts of time. When the local data reaches at least 24 hours ahead and ends before your chosen cutoff, Field Planner looks for later periods from the [ECMWF IFS 0.25° forecast](https://open-meteo.com/en/docs/ecmwf-api). It uses the nearest regional grid point. The model cannot resolve conditions at an individual lot. See the local forecast end and model run time in the store list. Check again closer to the storm.

Extended estimates use ECMWF data processed by [Open-Meteo on AWS Open Data](https://registry.opendata.aws/open-meteo/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Field Planner converts the snowfall water equivalent into an approximate snow depth using [Open-Meteo’s 7-to-1 convention](https://open-meteo.com/en/docs) and applies the same rolling thresholds. Actual depth varies with snow density.

The API reads the public model file locally using the reader in `requirements-api.txt`. It caches one compressed grid per process, using the 00 and 12 UTC runs after an eight-hour publication allowance. This step sends no store information. If the grid is unavailable the check keeps the local results, shows actual coverage and can retry the model on another check after 30 minutes. No subscription, key, database migration or background job is required.

[Watch video 19](../prototype/public/training/19.mp4) or [read the captions](../prototype/public/training/19.vtt). The demonstration uses fictional stores and amounts in northeast Ohio.
