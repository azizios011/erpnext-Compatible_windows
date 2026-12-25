import { mountVueIsland } from "@framework/ui/island";

import Page from "./classe_1_capitaux.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
