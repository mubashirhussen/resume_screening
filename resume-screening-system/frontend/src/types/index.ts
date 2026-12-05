export type Resume = {
    id: number;
    userId: number;
    content: string;
    skills: string[];
    createdAt: string;
    updatedAt: string;
};

export type Job = {
    id: number;
    title: string;
    description: string;
    createdAt: string;
    updatedAt: string;
};