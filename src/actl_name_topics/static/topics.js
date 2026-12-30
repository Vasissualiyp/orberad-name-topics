// A badge on each card: the agent's topic, with the summary as its tooltip.

export function register(sdk) {
  sdk.points.contribute('core.badges', {
    id: 'name-topics',
    place: 'card',
    order: 5,
    render(card) {
      const v = card.x?.['name-topics'];
      return v && v.topic ? { text: v.topic, tone: 'neutral', label: v.summary || v.topic } : null;
    },
  });
}
