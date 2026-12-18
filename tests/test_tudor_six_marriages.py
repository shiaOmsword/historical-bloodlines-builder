from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree

import pytest

from historical_bloodlines.application.dto import RawGenealogyRowDTO
from historical_bloodlines.application.services import GenealogyAssembler, GenealogyRowParser
from historical_bloodlines.config.render import load_render_config
from historical_bloodlines.infrastructure.graph import GraphvizGenealogyRenderer


ROWS = [
    ("Генрих VII", "Артур; Генрих VIII; Маргарита Тюдор; Мария Тюдор", "Елизавета Йоркская"),
    ("Елизавета Йоркская", "Артур; Генрих VIII; Маргарита Тюдор; Мария Тюдор", "Генрих VII"),
    ("Артур", None, "Екатерина Арагонская"),
    ("Генрих VIII", "Мария I; Елизавета I; Эдуард VI",
     "Екатерина Арагонская; Анна Болейн; Джейн Сеймур; 6) Екатерина Парр; 4) Анна Клевская; 5) Екатерина Говард"),
    ("Екатерина Арагонская", "Мария I", "Артур; Генрих VIII"),
    ("Анна Болейн", "Елизавета I", "Генрих VIII"),
    ("Джейн Сеймур", "Эдуард VI", "Генрих VIII"),
    ("Екатерина Парр", None, "Генрих VIII"),
    ("Екатерина Говард", None, "Генрих VIII"),
    ("Анна Клевская", None, "Генрих VIII"),
    ("Маргарита Тюдор", None, None),
    ("Мария Тюдор", None, None),
    ("Мария I", None, None),
    ("Елизавета I", None, None),
    ("Эдуард VI", None, None),
]


@pytest.mark.parametrize("profile", ["default", "plus2", "plus3", "publisher-review"])
def test_six_marriages_and_remarriage_keep_children_on_their_own_branch(tmp_path, profile):
    parser = GenealogyRowParser()
    genealogy = GenealogyAssembler().assemble(
        parser.parse(RawGenealogyRowDTO(
            source_sheet="Лист1", row_number=index, person_name=name,
            children_raw=children, spouses_raw=spouses,
            title_raw=None, reign_start_raw=None, reign_end_raw=None,
        ))
        for index, (name, children, spouses) in enumerate(ROWS, 1)
    )
    assert not genealogy.warnings

    renderer = GraphvizGenealogyRenderer(load_render_config(Path(f"config/render.{profile}.yaml")))
    path = renderer.render(genealogy, tmp_path / "tudors.svg", title="Тюдоры")
    geometry = renderer.last_geometry
    assert geometry is not None
    assert geometry["issues"] == ()

    by_name = {person.name: person.id for person in genealogy.persons.values()}
    root = ElementTree.parse(path).getroot()
    svg = "{http://www.w3.org/2000/svg}"
    node_titles = [node.text for node in root.iter(f"{svg}title")]
    for name in ("Генрих VIII", "Екатерина Арагонская"):
        assert node_titles.count(f"person_{by_name[name].hex}") == 1
    labels = [node.text for node in root.iter(f"{svg}text")]
    assert labels.count("браки") == 1
    for number in range(1, 7):
        assert sum(label.startswith(f"({number}) ") for label in labels if label) == 1
    assert len(geometry["remarriage_segments"]) == 2
    assert any("stroke-dasharray" in node.attrib for node in root.iter(f"{svg}path"))

    positions = geometry["positions"]
    henry = by_name["Генрих VIII"]
    wives = [by_name[name] for name in (
        "Екатерина Арагонская", "Анна Болейн", "Джейн Сеймур",
        "Анна Клевская", "Екатерина Говард", "Екатерина Парр",
    )]
    assert all(
        frozenset((henry, wife)) in geometry["marriage_connectors"] for wife in wives
    )
    assert positions[henry].top_y == positions[by_name["Артур"]].top_y
    assert {positions[wife].top_y for wife in wives} == {positions[wives[0]].top_y}
    assert positions[wives[0]].top_y > positions[henry].bottom
    assert sorted(wives, key=lambda wife: positions[wife].center_x) == wives

    arthur = positions[by_name["Артур"]]
    catherine = positions[wives[0]]
    stem, crossbar = geometry["remarriage_segments"]
    assert stem.x1 == stem.x2 == pytest.approx(arthur.center_x)
    assert stem.start[1] > arthur.bottom
    assert crossbar.end[0] == pytest.approx(catherine.left - 5)

    for child, mother in (
        ("Мария I", "Екатерина Арагонская"),
        ("Елизавета I", "Анна Болейн"),
        ("Эдуард VI", "Джейн Сеймур"),
    ):
        route = next(route for route in geometry["routes"] if by_name[child] in route.family.child_ids)
        pair = frozenset((henry, by_name[mother]))
        assert frozenset(route.family.parent_ids) == pair
        left, right, y = geometry["marriage_connectors"][pair]
        assert left == right
        assert left == pytest.approx(positions[by_name[mother]].center_x)
        assert route.source[1] == pytest.approx(y)
        assert route.targets[0][1] > route.source[1]

    boxes = list(positions.values())
    for index, position in enumerate(boxes):
        for other in boxes[index + 1:]:
            assert (
                other.left >= position.right or other.right <= position.left
                or other.top_y >= position.bottom or other.bottom <= position.top_y
            )
