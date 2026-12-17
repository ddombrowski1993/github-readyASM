from src.react_bet_colors import bet_colors


def test_duplicate_bet_boundaries_keep_saved_choices_and_resolve_before_filtering():
    saved = ["#007D57", "#007d57", "#2563eb", "#007d57", "#ffffff", "invalid"]
    areas = [dict(id=i, team_id=team, color=color)
             for i, (team, color) in enumerate(zip([1, 2, 3, 2, None, 4], saved))]
    stores = [dict(bet_team_id=team, latitude=40, longitude=-82) for team in range(1, 51)]
    colors = bet_colors(areas, stores)
    assert [a["color"] for a in areas] == saved
    assert colors[1] == "#007d57" and colors[3] == "#2563eb"
    assert colors[2] == areas[1]["display_color"]
    assert len({a["display_color"] for a in areas}) == len(areas)
    assert len(set(colors.values())) == 50
    assert bet_colors(areas[::-1], stores[::-1]) == colors
