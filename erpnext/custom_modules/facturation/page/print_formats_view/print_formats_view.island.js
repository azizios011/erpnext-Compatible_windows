import { mountVueIsland } from "@framework/ui/island";

import Page from "./print_formats_view.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
