import assert from "node:assert/strict";
import test from "node:test";
import { isCurrentAgentCard, selectedAgentCardView } from "../src/agentCardSelection.ts";

test("switching cards unmounts the old composer before the new card loads", () => {
  const cardA = { id: "card-a", messages: [{ attachments: [{ id: "private-a" }] }] };
  const cardB = { id: "card-b", messages: [] };

  const first = selectedAgentCardView(cardA.id, cardA);
  assert.equal(first?.card, cardA);

  // Selection changes synchronously while the previous detail response is still held.
  assert.equal(selectedAgentCardView(cardB.id, cardA), null);
  assert.equal(selectedAgentCardView(null, cardA), null);
  assert.equal(isCurrentAgentCard(cardB.id, cardA.id), false);
  assert.equal(isCurrentAgentCard(cardB.id, cardB.id), true);

  const second = selectedAgentCardView(cardB.id, cardB);
  assert.equal(second?.card, cardB);
  assert.notEqual(second?.key, first?.key);
  assert.equal(second?.card.messages.length, 0);
});
