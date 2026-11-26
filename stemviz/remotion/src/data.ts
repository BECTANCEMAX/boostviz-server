import {staticFile} from 'remotion';
import type {VizData} from './types';

const cache: Record<string, Promise<VizData>> = {};

export const resolveJob = async (job: string): Promise<string> => {
  if (job) return job;
  const res = await fetch(staticFile('jobs/latest.json'));
  if (!res.ok) throw new Error('Aucun job : lance d\'abord `python generate.py`');
  return (await res.json()).job as string;
};

export const loadData = (job: string): Promise<VizData> => {
  if (!cache[job]) {
    cache[job] = fetch(staticFile(`jobs/${job}/data.json`)).then((r) => {
      if (!r.ok) throw new Error(`data.json introuvable pour « ${job} »`);
      return r.json();
    });
  }
  return cache[job];
};
