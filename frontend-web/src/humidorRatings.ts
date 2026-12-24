export const ratingCategories = [
  { key: 'appearance', label: 'Appearance', weight: 10, guidance: 'Wrapper color, sheen, veins, uniformity, visual appeal' },
  { key: 'construction', label: 'Construction', weight: 10, guidance: 'Firmness, soft spots, seams, cap, integrity' },
  { key: 'draw', label: 'Draw', weight: 15, guidance: 'Resistance, airflow, smoke production' },
  { key: 'burn', label: 'Burn', weight: 15, guidance: 'Evenness, ash retention, touch-ups, relights' },
  { key: 'flavor', label: 'Flavor', weight: 30, guidance: 'Taste, richness, complexity, smoothness, finish' },
  { key: 'overall_experience', label: 'Overall Experience', weight: 20, guidance: 'Enjoyment and satisfaction' },
] as const;

export type RatingKey = typeof ratingCategories[number]['key'];
export type RatingDraft = Record<RatingKey, number | null>;
export type Ratings = Record<RatingKey, number>;
export const emptyRatings = (): RatingDraft => ({ appearance: null, construction: null, draw: null, burn: null, flavor: null, overall_experience: null });
export const validRating = (value: number | null): value is number => value !== null && Number.isFinite(value) && value >= 0 && value <= 10 && Number.isInteger(value * 2);
export const completeRatings = (draft: RatingDraft): draft is Ratings => ratingCategories.every(category => validRating(draft[category.key]));
export const completedCount = (draft: RatingDraft) => ratingCategories.filter(category => validRating(draft[category.key])).length;
export const contribution = (rating: number, weight: number) => rating * weight / 10;
export const ratingTotal = (draft: RatingDraft) => ratingCategories.reduce((total, category) => {
  const value = draft[category.key];
  return total + (validRating(value) ? contribution(value, category.weight) : 0);
}, 0);
export const scoreText = (score: number) => Number.isInteger(score) ? String(score) : score.toFixed(2).replace(/0$/, '');
