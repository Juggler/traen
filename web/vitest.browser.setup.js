// Before each browser test: what jsdom lacks and the app calls (`stubWindow`). A test that needs one of
// them to answer otherwise stubs it again in its own beforeEach, which runs after this one.
import { beforeEach } from "vitest";
import { stubWindow } from "./src/lib/testing.js";

beforeEach(stubWindow);
