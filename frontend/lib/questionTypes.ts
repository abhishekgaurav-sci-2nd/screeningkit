/** The four question categories, named the same on every screen. Spoken is not a category of its own: it is part of Scenario-based. */
export const QUESTION_TYPE_LABEL = {
  mcq: "MCQ",
  theory: "Written",
  scenario: "Scenario-based(spoken)",
  coding: "Coding",
} as const;
export type QuestionKind = keyof typeof QUESTION_TYPE_LABEL;
