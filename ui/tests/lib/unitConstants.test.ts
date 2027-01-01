import {describe, expect, it} from "vitest";
import {INVERSE_ABSOLUTE_PERCENT} from "../../lib/unitConstants";

describe("unitConstants", () => {
	it("maps Inversed Modifier Percent to its dogma unit ID", () => {
		expect(INVERSE_ABSOLUTE_PERCENT).toEqual(111);
	});
});
