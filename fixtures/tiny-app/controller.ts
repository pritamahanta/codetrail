import { applyForJob } from './applications';

export const handleApplication = (deadline: number, now: number): string => {
  return applyForJob(deadline, now);
};
