export class Queue {
  constructor() {
    this.jobs = [];
  }
  push(job) {
    this.jobs.push(wrap(job));
  }
}

function wrap(job) {
  return { job, tries: 0 };
}
