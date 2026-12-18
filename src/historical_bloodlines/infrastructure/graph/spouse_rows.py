from __future__ import annotations

from dataclasses import dataclass, replace
from uuid import UUID

import networkx as nx

from historical_bloodlines.domain import Genealogy, Person
from historical_bloodlines.infrastructure.graph.connector_routing import Segment
from historical_bloodlines.infrastructure.graph.models import PartnerComponent, PersonPosition


@dataclass(frozen=True)
class SpouseRow:
    principal: UUID
    spouses: tuple[UUID, ...]
    other_partner: UUID | None = None
    shared_spouse: UUID | None = None

    HEADER_HEIGHT = 24.0
    REMARRIAGE_GAP = 26.0

    def place(self, component: PartnerComponent, gap: float) -> None:
        boxes = component.person_boxes
        top_people = [self.principal]
        if self.other_partner is not None:
            top_people.append(self.other_partner)
        row_top = max(boxes[person_id].height for person_id in top_people) + self.HEADER_HEIGHT

        offsets = component.person_offsets
        width = sum(boxes[person_id].width for person_id in self.spouses) + gap * (len(self.spouses) - 1)
        offsets[self.principal] = 0.0
        cursor = -width / 2
        for spouse_id in self.spouses:
            offsets[spouse_id] = cursor + boxes[spouse_id].width / 2
            component.person_y_offsets[spouse_id] = row_top
            cursor += boxes[spouse_id].width + gap

        if self.other_partner is not None:
            side = -1 if self.shared_spouse == self.spouses[0] else 1
            offsets[self.other_partner] = side * (
                width / 2 + self.REMARRIAGE_GAP + boxes[self.other_partner].width / 2
            )

        left = min(offsets[p] - box.width / 2 for p, box in boxes.items())
        right = max(offsets[p] + box.width / 2 for p, box in boxes.items())
        center = (left + right) / 2
        for person_id in offsets:
            offsets[person_id] -= center
        component.width = right - left
        component.height = row_top + max(boxes[p].height for p in self.spouses)

    def remarriage_segments(
        self, positions: dict[UUID, PersonPosition], attachment_offset: float,
    ) -> tuple[Segment, ...]:
        if self.other_partner is None or self.shared_spouse is None:
            return ()
        side_person = positions[self.other_partner]
        spouse = positions[self.shared_spouse]
        x = side_person.center_x
        y = spouse.top_y + attachment_offset
        near_edge = spouse.left - 5.0 if x < spouse.center_x else spouse.right + 5.0
        return (
            Segment(x, side_person.bottom + 5.0, x, y),
            Segment(x, y, near_edge, y),
        )


class SpouseRows:
    """Place a person's marriages together under their own generational line."""

    def __init__(self, genealogy: Genealogy, pairs: set[frozenset[UUID]]) -> None:
        self.groups: dict[UUID, SpouseRow] = {}
        self.numbers: dict[UUID, int] = {}
        self.sources: dict[frozenset[UUID], UUID] = {}
        self.pairs: set[frozenset[UUID]] = set()

        graph = nx.Graph()
        graph.add_edges_from(tuple(pair) for pair in pairs)
        orders = {}
        for marriage in genealogy.marriages:
            orders[marriage.spouse_a_id, marriage.spouse_b_id] = marriage.order_for_a
            orders[marriage.spouse_b_id, marriage.spouse_a_id] = marriage.order_for_b
        parent_sets = {relation.parent_ids for relation in genealogy.family_child_relations}
        children = {relation.child_id for relation in genealogy.family_child_relations}

        def row(person_id: UUID) -> int:
            return genealogy.persons[person_id].source_key.row_number

        for component in sorted(nx.connected_components(graph), key=lambda people: min(map(row, people))):
            principal = min(component, key=lambda p: (-graph.degree[p], row(p)))
            if graph.degree[principal] < 3 or not nx.is_tree(graph.subgraph(component)):
                continue
            spouses = tuple(sorted(graph[principal], key=lambda p: (
                orders.get((principal, p)) is None, orders.get((principal, p)) or 0, row(p),
            )))
            others = component.difference((principal, *spouses))
            if len(others) > 1 or (len(spouses) == 3 and not others):
                continue
            if children.intersection(spouses) or any(
                frozenset((person_id,)) in parent_sets for person_id in (principal, *spouses)
            ):
                continue
            if any(
                genealogy.persons[person_id].layout_hint.generation is not None
                or genealogy.persons[person_id].layout_hint.order is not None
                for person_id in spouses
            ):
                continue

            other_partner = next(iter(others), None)
            shared_spouse = None
            if other_partner is not None:
                shared_spouse = next(iter(graph[other_partner]))
                if shared_spouse not in (spouses[0], spouses[-1]) or any(
                    other_partner in parents for parents in parent_sets
                ):
                    continue
            self.groups[principal] = SpouseRow(principal, spouses, other_partner, shared_spouse)
            self.pairs.update(frozenset(edge) for edge in graph.subgraph(component).edges)
            for number, spouse_id in enumerate(spouses, 1):
                self.numbers[spouse_id] = number
                self.sources[frozenset((principal, spouse_id))] = spouse_id

    def label_person(self, person: Person) -> Person:
        number = self.numbers.get(person.id)
        return replace(person, name=f"({number}) {person.name}") if number is not None else person
