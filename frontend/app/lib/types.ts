export type WorkMode = 'online' | 'offline' | 'both'
export type StudentProfile = {
  name?: string | null; course?: string | null; year?: number | null; college?: string | null; college_location?: string | null
  locality?: string | null; precise_location_consent?: boolean; skills: string[]; work_experience?: string | null
  preferred_categories: string[]; preferred_days: number[]; preferred_shifts: string[]; work_mode: WorkMode
  minimum_hourly_pay?: number | null; max_commute_km: number; max_commute_minutes: number; max_weekly_hours: number
}
export type TimetableEvent = {day:number;start:string;end:string;subject:string;location?:string|null;confidence?:number}
export type Availability = {day:number;start:string;end:string;kind:'available'|'class'|'unavailable'}
export type Timetable = {id?:number;title?:string;confirmed:boolean;events:TimetableEvent[];availability:Availability[]}
export type JobShift = {day:number;start:string;end:string;minimum_age?:number|null}
export type Job = {id:number;title:string;employer:string;description:string;category:string;work_mode:Exclude<WorkMode,'both'>;hourly_pay?:number|null;payment_period?:string|null;location?:string|null;source_url:string;status:string;required_skills:string[];shifts:JobShift[];commute_minutes?:number|null;commute_distance_km?:number|null}
export type ScoreBreakdown = {schedule:number;skills:number;location:number;salary:number;preference:number;flexibility:number}
export type JobRecommendation = {job_id:number;score:number;eligible:boolean;blockers:string[];reasons:string[];components:ScoreBreakdown;explanation:string;verification:string;commute:{minutes:number|null;distance_km:number|null;status:string};job:Job}
export type Employer = {id:number;name:string;verified:boolean}
export type EmployerJob = {id:number;title:string;description:string;category:string;work_mode:Exclude<WorkMode,'both'>;hourly_pay:number|null;status:string;active:boolean;source_url:string;required_skills?:string[]}
export type EmployerApplicant = {application_id:number;status:string;created_at:string;student_email:string}
export type SavedJob = {id:number;title:string;category:string;work_mode:string;status:string;saved_at:string}
export type Application = {id:number;status:string;created_at:string;job:{id:number;title:string;category:string;source_url:string}}
export type ApiError = {detail?:string|{msg?:string;loc?:unknown[]}}
export type Page<T> = {items:T[];total:number;page:number;page_size:number;empty_reason:string|null}
export type DashboardSummary = {available_hours_per_week:number;free_days:number;saved_jobs:number;applications:number;confirmed_timetable:boolean}
export type JobDetailData = Job
export type TokenPair = {access_token?:string;refresh_token?:string;token_type:'bearer'|'cookie';user?:{id:number;email:string;role:'student'|'employer'}}
