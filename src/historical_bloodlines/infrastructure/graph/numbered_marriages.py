from __future__ import annotations

from collections import defaultdict
from itertools import takewhile, zip_longest
from uuid import UUID

import networkx as nx

from historical_bloodlines.domain import Genealogy
from historical_bloodlines.infrastructure.graph.models import PartnerComponent


class NumberedMarriages:
    """Use matching references where a row would need several long bridges."""

    def __init__(
        self, genealogy: Genealogy, pairs: set[frozenset[UUID]], font_size: float,
    ) -> None:
        self.numbers: dict[frozenset[UUID], int] = {}
        self.sources: dict[frozenset[UUID], UUID] = {}
        self.offsets: dict[UUID, dict[int, float]] = {}

        graph = nx.Graph()
        graph.add_edges_from(tuple(pair) for pair in pairs)
        row = {person.id: person.source_key.row_number for person in genealogy.persons.values()}
        memberships: dict[UUID, list[int]] = defaultdict(list)

        for component in sorted(nx.connected_components(graph), key=lambda ids: min(row[p] for p in ids)):
            people = sorted(component, key=lambda p: (-graph.degree[p], row[p]))
            largest_degree = graph.degree[people[0]]
            if largest_degree < 4 and (largest_degree < 3 or graph.degree[people[1]] < 2):
                continue
            for person_id in people:
                for spouse_id in sorted(graph[person_id], key=row.__getitem__):
                    pair = frozenset((person_id, spouse_id))
                    if pair in self.numbers:
                        continue
                    number = len(self.numbers) + 1
                    self.numbers[pair] = number
                    # Attach descendants at the other spouse's copy of this reference.
                    self.sources[pair] = spouse_id
                    memberships[person_id].append(number)
                    memberships[spouse_id].append(number)

        # Reserve the centre for a single-parent descent line when needed.
        single_parents = {
            next(iter(relation.parent_ids))
            for relation in genealogy.family_child_relations
            if len(relation.parent_ids) == 1
        }
        marker_width = (len(str(len(self.numbers))) + 1) * font_size * 0.65
        self.slot_width = marker_width + 7.0
        for person_id, numbers in memberships.items():
            slots = len(numbers)
            reserve_center = person_id in single_parents and slots % 2 == 1
            if reserve_center:
                slots += 1
            offsets = [(index - (slots - 1) / 2) * self.slot_width for index in range(slots)]
            if reserve_center:
                del offsets[slots // 2]
            self.offsets[person_id] = dict(zip(numbers, offsets, strict=True))

        people_with_descent = {
            person_id
            for relation in genealogy.family_child_relations
            for person_id in (relation.child_id, *relation.parent_ids)
        }
        self.terminal_partners = {
            person_id: next(iter(graph[person_id]))
            for person_id in memberships.keys() - people_with_descent
            if graph.degree[person_id] == 1
            and genealogy.persons[person_id].layout_hint.order is None
            and genealogy.persons[person_id].layout_hint.generation is None
        }

    def width(self, person_id: UUID) -> float:
        return 2 * max(map(abs, self.offsets[person_id].values())) + self.slot_width

    def source(self, pair: frozenset[UUID]) -> tuple[UUID, float]:
        person_id = self.sources[pair]
        return person_id, self.offsets[person_id][self.numbers[pair]]

    def pack_terminal_partners(self, component: PartnerComponent, gap: float) -> None:
        """Stack edge groups of spouses without touching any descent anchors."""
        boxes = component.person_boxes
        offsets = component.person_offsets
        for from_left in (True, False):
            edge_order = component.person_ids if from_left else component.person_ids[::-1]
            spouse = self.terminal_partners.get(edge_order[0])
            if spouse is None:
                continue
            people = list(takewhile(lambda p: self.terminal_partners.get(p) == spouse, edge_order))
            if len(people) < 3:
                continue
            if not from_left:
                people.reverse()
            split = (len(people) + 1) // 2
            top, bottom = people[:split], people[split:]
            columns = [
                (first,) if second is None else (first, second)
                for first, second in zip_longest(top, bottom)
            ]
            column_widths = [max(boxes[p].width for p in column) for column in columns]
            lower_top = max(boxes[p].height for p in top) + 10.0
            if from_left:
                rightmost = people[-1]
                width = sum(column_widths) + gap * (len(columns) - 1)
                cursor = offsets[rightmost] + boxes[rightmost].width / 2 - width
            else:
                leftmost = people[0]
                cursor = offsets[leftmost] - boxes[leftmost].width / 2
            for column, width in zip(columns, column_widths, strict=True):
                for person_id in column:
                    offsets[person_id] = cursor + width / 2
                cursor += width + gap
            for person_id in bottom:
                component.person_y_offsets[person_id] = lower_top
                component.height = max(component.height, lower_top + boxes[person_id].height)

        if component.person_y_offsets:
            left = min(offsets[p] - box.width / 2 for p, box in boxes.items())
            right = max(offsets[p] + box.width / 2 for p, box in boxes.items())
            center = (left + right) / 2
            for person_id in offsets:
                offsets[person_id] -= center
            component.width = right - left
