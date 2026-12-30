import test from "node:test";
import assert from "node:assert/strict";
import { trackChatViewport } from "../src/components/chat/useChatViewport.ts";

test("chat follows a keyboard resize, pan and rotation, then releases its listeners", () => {
  const properties = new Map();
  const style = {
    setProperty: (name, value) => properties.set(name, value),
    removeProperty: name => properties.delete(name)
  };
  const viewport = Object.assign(new EventTarget(), { height: 568, offsetTop: 0 });
  const cleanup = trackChatViewport({ style }, viewport);
  assert.equal(properties.get("--chat-height"), "568px");
  assert.equal(properties.get("--chat-top"), "0px");

  viewport.height = 224.5;
  viewport.dispatchEvent(new Event("resize"));
  viewport.offsetTop = 70;
  viewport.dispatchEvent(new Event("scroll"));
  assert.equal(properties.get("--chat-height"), "224.5px");
  assert.equal(properties.get("--chat-top"), "70px");

  Object.assign(viewport, { height: 320, offsetTop: 0 });
  viewport.dispatchEvent(new Event("resize"));
  assert.equal(properties.get("--chat-height"), "320px");
  assert.equal(properties.get("--chat-top"), "0px");
  cleanup();
  viewport.dispatchEvent(new Event("resize"));
  viewport.dispatchEvent(new Event("scroll"));
  assert.equal(properties.size, 0);
});
