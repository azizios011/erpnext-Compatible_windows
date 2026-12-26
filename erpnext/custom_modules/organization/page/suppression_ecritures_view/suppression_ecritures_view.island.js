import { mountVueIsland } from "@framework/ui/island";

import Page from "./suppression_ecritures_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
