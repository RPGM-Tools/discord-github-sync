// A post files once it has a category tag and a project tag. When either is missing the bot asks with
// buttons and a menu, so a member never has to find Discord's tag picker to get a report through.

const TAG_PICK = "tagpick:";

export function tagPrompt(family, route, threadId) {
  const needCategory = !route.trigger;
  const needProject = !route.productKey;
  if (!needCategory && !needProject) return null;
  const content = needCategory && needProject
    ? "I need two things before I pass this along: is it a bug or a feature idea, and which project is it about? Pick below."
    : needProject
      ? "Which project is this about? Pick it below and I will pass it along."
      : "Is this a bug or a feature idea? Pick one below and I will pass it along.";
  const components = [];
  if (needCategory) {
    components.push({
      type: 1,
      components: Object.keys(family.categoryTags).map((tagName) => ({
        type: 2,
        style: 1,
        label: tagName,
        custom_id: `${TAG_PICK}${threadId}:${tagName}`.slice(0, 100),
      })),
    });
  }
  if (needProject) {
    components.push({
      type: 1,
      components: [{
        type: 3,
        custom_id: `${TAG_PICK}${threadId}`,
        placeholder: "Pick the project",
        options: Object.values(family.products).slice(0, 25).map((product) => ({ label: product.tag, value: product.tag })),
      }],
    });
  }
  return { content, components };
}

/** Returns { threadId, tagName } for a tag-picker interaction, or null. */
export function parseTagPick(customId, values = []) {
  if (!customId?.startsWith(TAG_PICK)) return null;
  const rest = customId.slice(TAG_PICK.length);
  const split = rest.indexOf(":");
  if (split === -1) return values[0] ? { threadId: rest, tagName: values[0] } : null;
  return { threadId: rest.slice(0, split), tagName: rest.slice(split + 1) };
}
