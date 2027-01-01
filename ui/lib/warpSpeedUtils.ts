import type {DogmaTypeAttribute} from "~/refdata-openapi";

export const BASE_WARP_SPEED_ATTRIBUTE_ID = 1281;
export const WARP_SPEED_MULTIPLIER_ATTRIBUTE_ID = 600;

export function combinedWarpSpeed(dogmaAttributes: { [key: string]: DogmaTypeAttribute } | undefined): number | undefined {
	const base = dogmaAttributes?.[BASE_WARP_SPEED_ATTRIBUTE_ID]?.value;
	const multiplier = dogmaAttributes?.[WARP_SPEED_MULTIPLIER_ATTRIBUTE_ID]?.value;
	if (base === undefined || multiplier === undefined) {
		return undefined;
	}
	return base * multiplier;
}
