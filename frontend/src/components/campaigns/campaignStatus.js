export const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

export const canFollowUp = (campaign) =>
  Boolean(campaign.follow_up_template_id) &&
  (campaign.status === "RUNNING" || campaign.status === "COMPLETED");
