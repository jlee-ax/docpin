import {createHash} from "node:crypto";
import {stableLayoutJson, validateLayout} from "../assets/answer-layout.js";
import {unsafeString} from "./docpin-client.js";

const sha = text => createHash("sha256").update(text, "utf8").digest("hex");
const keys = ["version", "body_sha256", "layout_sha256", "layout"];

// This binds layout to delivered bytes, not to source or citation authority.
export function sealLayout(text, layout) {
  if (!validateLayout(text, layout) || unsafeString(text)) throw Error("answer_layout_invalid");
  const canonical = stableLayoutJson(layout);
  return {version: 2, body_sha256: sha(text), layout_sha256: sha(canonical), layout: JSON.parse(canonical)};
}

export function verifyLayout(text, envelope) {
  if (!envelope || typeof envelope !== "object" || ![Object.prototype, null].includes(Object.getPrototypeOf(envelope))
    || Reflect.ownKeys(envelope).length !== keys.length || !keys.every(k => {
      const field = Object.getOwnPropertyDescriptor(envelope, k);
      return field?.enumerable && Object.hasOwn(field, "value");
    }) || envelope.version !== 2 || !validateLayout(text, envelope.layout) || unsafeString(text)) return false;
  return envelope.body_sha256 === sha(text) && envelope.layout_sha256 === sha(stableLayoutJson(envelope.layout));
}
