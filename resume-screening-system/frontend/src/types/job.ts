export interface Job {
    id: number;
    title: string;
    description: string;
    requirements: string[];
    createdAt: Date;
    updatedAt: Date;
}