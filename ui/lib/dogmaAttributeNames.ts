import type {DogmaAttribute} from "~/refdata-openapi";
import {tr} from "./translate";

export function attributeDisplayName(attribute: Pick<DogmaAttribute, "name" | "displayName">, locale: string): string | undefined {
	return tr(attribute.displayName, locale) || attribute.name;
}
