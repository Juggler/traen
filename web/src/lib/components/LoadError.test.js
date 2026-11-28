// The error card (m003 UX-017), server-rendered: who it blames is read from the error's type and
// status (api.js's typed errors), never from its words.
import { describe, expect, it } from "vitest";
import { render } from "svelte/server";

import { HttpError, MalformedResponseError, NetworkError, TimeoutError } from "../api.js";
import LoadError from "./LoadError.svelte";

const card = (error) => render(LoadError, { props: { error, onretry: () => {} } }).body;
const SERVER = "The server didn’t answer as it should";
const REFUSED = "The server refused this request.";
const CONNECTION = "Check your connection and try again.";

describe("the error card", () => {
  it.each([
    ["with no words of its own", new HttpError(503)],
    ["whatever its words", new HttpError(500, { detail: "Unavailable" })],
  ])("blames the server for a 5xx %s", (_, error) => {
    const body = card(error);
    expect(body).toContain(SERVER);
    expect(body).not.toContain(CONNECTION);
  });

  it.each([
    ["a 404", new HttpError(404, { detail: "Not found" })],
    ["a 403", new HttpError(403)],
    ["a 409", new HttpError(409, { detail: "Conflict" })],
  ])("says the server refused the request after %s, never the connection: it answered", (_, error) => {
    const body = card(error);
    expect(body).toContain(REFUSED);
    expect(body).not.toContain(CONNECTION);
    expect(body).not.toContain(SERVER);
  });

  it.each([
    ["a request that never reached it", new NetworkError(new TypeError("Load failed"))],
    ["a timeout", new TimeoutError(30000)],
    ["an answer cut off", new MalformedResponseError(200)],
    ["an error with no status", new Error("Refresh did not finish")],
  ])("asks to check the connection after %s", (_, error) => {
    expect(card(error)).toContain(CONNECTION);
  });

  it("keeps the server's own message, small, for whoever reports it", () => {
    expect(card(new HttpError(500, { detail: "boom" }))).toContain("HTTP 500: boom");
    expect(card(new NetworkError(new TypeError("x")))).toContain("NetworkError: could not reach the server");
  });

  it("names no status for an answer cut off: its 2xx is no HTTP failure", () => {
    const body = card(new MalformedResponseError(200));
    expect(body).not.toContain("HTTP 200");
    expect(body).toContain("MalformedResponseError: the server's answer was cut off or malformed");
  });
});
